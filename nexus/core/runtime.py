"""NEXUS core runtime.

Executes plans asynchronously with bounded concurrency, per-subtask routing,
retries with exponential backoff, circuit breaking, cancellation, verification,
and persistent event history. A slow model never blocks the API: tasks run in
background asyncio tasks unless the caller explicitly waits.
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from nexus.core.planner import Plan, PlanStep, Planner
from nexus.errors import (
    NexusError,
    NoRouteAvailable,
    NotFoundError,
    ProviderError,
    ProviderUnavailable,
    TaskCancelled,
    ValidationFailure,
)
from nexus.logging_setup import get_logger
from nexus.storage.models import Event, RoutingDecision, Subtask, Task
from nexus.utils import new_id, utcnow

if TYPE_CHECKING:
    from nexus.services import Services

logger = get_logger(__name__)

TERMINAL_STATUSES = {"completed", "failed", "cancelled"}
MAX_REQUEST_CHARS = 20_000


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def task_to_dict(task: Task, *, include_subtasks: bool = True) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": task.id,
        "request": task.request,
        "category": task.category,
        "priority": task.priority,
        "mode": task.mode,
        "status": task.status,
        "output": task.output,
        "error": task.error,
        "plan": task.plan,
        "verification": task.verification,
        "constraints": task.constraints,
        "meta": task.meta,
        "created_at": task.created_at,
        "started_at": task.started_at,
        "finished_at": task.finished_at,
        "duration_ms": task.duration_ms,
    }
    if include_subtasks:
        data["subtasks"] = [
            {
                "id": subtask.id,
                "key": subtask.key,
                "title": subtask.title,
                "capability": subtask.capability,
                "depends_on": subtask.depends_on,
                "status": subtask.status,
                "output": subtask.output,
                "error": subtask.error,
                "provider": subtask.provider_name,
                "model": subtask.model_name,
                "attempts": subtask.attempts,
                "duration_ms": subtask.duration_ms,
                "started_at": subtask.started_at,
                "finished_at": subtask.finished_at,
            }
            for subtask in task.subtasks
        ]
    return data


class Runtime:
    def __init__(self, services: Services) -> None:
        self.services = services
        self._jobs: dict[str, asyncio.Task] = {}
        self._cancelled: set[str] = set()
        self._semaphore = asyncio.Semaphore(services.settings.max_concurrent_subtasks)
        self.started_at = utcnow()

    # ------------------------------------------------------------- lifecycle
    def recover_interrupted(self) -> int:
        """Mark tasks left running by a previous process as failed, honestly."""
        with self.services.db.session() as session:
            stale = session.scalars(
                select(Task).where(Task.status.in_(("queued", "planning", "running", "verifying")))
            ).all()
            for task in stale:
                task.status = "failed"
                task.error = "Interrupted: the NEXUS runtime stopped before this task finished."
                task.finished_at = utcnow()
            count = len(stale)
        if count:
            logger.warning("marked %s interrupted task(s) as failed", count)
        return count

    def shutdown(self) -> None:
        for job in list(self._jobs.values()):
            job.cancel()
        self._jobs.clear()

    @property
    def active_tasks(self) -> int:
        return len(self._jobs)

    # ---------------------------------------------------------------- submit
    async def submit(
        self,
        request: str,
        *,
        mode: str | None = None,
        priority: int = 5,
        constraints: dict[str, Any] | None = None,
        wait: bool = False,
    ) -> dict[str, Any]:
        if not request or not request.strip():
            raise ValidationFailure("Task request must not be empty")
        if len(request) > MAX_REQUEST_CHARS:
            raise ValidationFailure(f"Task request exceeds {MAX_REQUEST_CHARS} characters")
        resolved_mode = mode or self.services.settings.default_mode
        self.services.router.resolve_policy(resolved_mode)  # validates the mode early
        task_id = new_id("task_")
        with self.services.db.session() as session:
            task = Task(
                id=task_id,
                request=request.strip(),
                category="general",
                priority=max(1, min(10, int(priority))),
                mode=resolved_mode,
                status="queued",
                constraints=constraints or {},
            )
            session.add(task)
        self.emit(task_id, "task.created", "Task accepted", {"mode": resolved_mode})
        if wait:
            await self._run(task_id)
        else:
            job = asyncio.create_task(self._run(task_id), name=f"nexus-task-{task_id}")
            self._jobs[task_id] = job
            job.add_done_callback(lambda _job, tid=task_id: self._jobs.pop(tid, None))
        return self.get(task_id)

    async def cancel(self, task_id: str) -> dict[str, Any]:
        task = self._load_task(task_id)
        if task.status in TERMINAL_STATUSES:
            return task_to_dict(task)
        self._cancelled.add(task_id)
        job = self._jobs.get(task_id)
        if job and not job.done():
            job.cancel()
        else:
            self._mark_cancelled(task_id)
        return self.get(task_id)

    # ------------------------------------------------------------------ read
    def _load_task(self, task_id: str) -> Task:
        with self.services.db.session() as session:
            task = session.scalar(
                select(Task).options(selectinload(Task.subtasks)).where(Task.id == task_id)
            )
            if task is None:
                raise NotFoundError(f"Task '{task_id}' not found")
            session.expunge_all()
            return task

    def get(self, task_id: str) -> dict[str, Any]:
        return task_to_dict(self._load_task(task_id))

    def list_tasks(
        self,
        *,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        with self.services.db.session() as session:
            statement = select(Task).options(selectinload(Task.subtasks))
            if status:
                statement = statement.where(Task.status == status)
            statement = statement.order_by(Task.created_at.desc()).limit(limit).offset(offset)
            tasks = session.scalars(statement).all()
            session.expunge_all()
        return {"items": [task_to_dict(task) for task in tasks], "limit": limit, "offset": offset}

    def events(self, task_id: str, after_id: int = 0) -> list[dict[str, Any]]:
        with self.services.db.session() as session:
            rows = session.scalars(
                select(Event)
                .where(Event.task_id == task_id, Event.id > after_id)
                .order_by(Event.id)
            ).all()
            return [
                {
                    "id": row.id,
                    "type": row.type,
                    "message": row.message,
                    "payload": row.payload,
                    "created_at": _iso(row.created_at),
                }
                for row in rows
            ]

    # ----------------------------------------------------------------- events
    def emit(
        self, task_id: str | None, event_type: str, message: str = "", payload: dict | None = None
    ) -> dict[str, Any]:
        with self.services.db.session() as session:
            event = Event(task_id=task_id, type=event_type, message=message, payload=payload or {})
            session.add(event)
        envelope = {
            "task_id": task_id,
            "type": event_type,
            "message": message,
            "payload": payload or {},
            "created_at": utcnow().isoformat(),
        }
        self.services.bus.publish(envelope, task_id)
        return envelope

    # ------------------------------------------------------------- execution
    async def _run(self, task_id: str) -> None:
        started = time.perf_counter()
        self.emit(task_id, "task.started", "Execution started")
        try:
            task = self._load_task(task_id)
            plan = self.services.planner.plan(
                task.request, mode=task.mode, constraints=task.constraints
            )
            self._apply_plan(task_id, plan)
            self.emit(
                task_id,
                "plan.created",
                f"Plan created with {len(plan.steps)} step(s)",
                {"category": plan.category, "plan": plan.to_dict()},
            )
            outputs: dict[str, str] = {}
            plan_dict = plan.to_dict()
            order = self.services.planner.execution_order(plan_dict)
            memory_context = self._memory_context(task.request)
            if memory_context:
                self.emit(
                    task_id, "memory.used", f"{len(memory_context)} memory record(s) attached"
                )
            for step in order:
                if task_id in self._cancelled:
                    raise TaskCancelled("Task cancelled before the next step")
                output = await self._run_step(task, step, outputs, plan, memory_context)
                outputs[step.key] = output

            final_key = order[-1]["key"]
            final_output = outputs[final_key]
            self._set_status(task_id, "verifying")
            verification = await self._verify(task, plan, order[-1], final_output)
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            with self.services.db.session() as session:
                task_row = session.get(Task, task_id)
                if task_row is None:
                    return
                task_row.status = "completed"
                task_row.output = final_output
                task_row.verification = verification
                task_row.finished_at = utcnow()
                task_row.duration_ms = duration_ms
            self.emit(
                task_id,
                "task.completed",
                f"Completed in {duration_ms:.0f} ms",
                {"verification": verification.get("status"), "duration_ms": duration_ms},
            )
        except asyncio.CancelledError:
            self._mark_cancelled(task_id)
            self.emit(task_id, "task.cancelled", "Task cancelled")
            raise
        except TaskCancelled as exc:
            self._mark_cancelled(task_id, str(exc))
            self.emit(task_id, "task.cancelled", str(exc))
        except NoRouteAvailable as exc:
            self._fail(task_id, exc, started)
        except NexusError as exc:
            self._fail(task_id, exc, started)
        except Exception as exc:  # pragma: no cover - defensive
            logger.exception("unexpected task failure")
            self._fail(task_id, exc, started)
        finally:
            self._jobs.pop(task_id, None)
            self._cancelled.discard(task_id)

    def _apply_plan(self, task_id: str, plan: Plan) -> None:
        with self.services.db.session() as session:
            task = session.get(Task, task_id)
            if task is None:
                raise NotFoundError(f"Task '{task_id}' not found")
            task.status = "planning"
            task.category = plan.category
            task.plan = plan.to_dict()
            task.started_at = utcnow()
            for position, step in enumerate(plan.steps):
                session.add(
                    Subtask(
                        task_id=task_id,
                        key=step.key,
                        position=position,
                        title=step.title,
                        capability=step.capability,
                        depends_on=list(step.depends_on),
                        status="pending",
                    )
                )
            task.status = "running"

    async def _run_step(
        self,
        task: Task,
        step: dict[str, Any],
        outputs: dict[str, str],
        plan: Plan,
        memory_context: str,
    ) -> str:
        key = step["key"]
        capability = step["capability"]
        messages = self._build_messages(task, step, outputs, plan, memory_context)
        max_attempts = max(1, self.services.settings.max_task_attempts)
        last_error: Exception | None = None
        for attempt in range(1, max_attempts + 1):
            self._mark_subtask(task.id, key, status="running", attempts=attempt, started=True)
            try:
                decision = self.services.router.route(
                    capability, mode=task.mode, constraints=task.constraints
                )
            except NoRouteAvailable as exc:
                self._mark_subtask(task.id, key, status="failed", error=exc.message)
                raise
            with self.services.db.session() as session:
                session.add(
                    RoutingDecision(
                        task_id=task.id,
                        subtask_key=key,
                        capability=capability,
                        provider_name=decision.component.provider_name,
                        model_name=decision.component.model_name,
                        score=decision.score,
                        mode=task.mode,
                        explanation=decision.explanation,
                    )
                )
            self.emit(
                task.id,
                "subtask.routed",
                f"{step['title']} -> {decision.component.provider_name}::"
                f"{decision.component.model_name}",
                {
                    "subtask": key,
                    "provider": decision.component.provider_name,
                    "model": decision.component.model_name,
                    "score": round(decision.score, 4),
                    "reason": decision.explanation.get("reason"),
                },
            )
            started = time.perf_counter()
            try:
                async with self._semaphore:
                    result = await asyncio.wait_for(
                        self.services.call_model(
                            provider_name=decision.component.provider_name,
                            model_name=decision.component.model_name,
                            messages=messages,
                            temperature=0.2,
                            response_format=(
                                {"type": "json_object"}
                                if step.get("output_format") == "json"
                                else None
                            ),
                        ),
                        timeout=self.services.settings.subtask_timeout_s,
                    )
            except asyncio.TimeoutError as exc:
                last_error = ProviderError(
                    f"Step timed out after {self.services.settings.subtask_timeout_s}s"
                )
                self.services.breakers.record_failure(
                    decision.component.provider_name, decision.component.model_name
                )
                self.emit(task.id, "subtask.retry", f"{key}: timeout (attempt {attempt})")
                if attempt < max_attempts:
                    await asyncio.sleep(self.services.settings.retry_backoff_s * attempt)
                    continue
                self._mark_subtask(task.id, key, status="failed", error=str(last_error))
                raise last_error from exc
            except (ProviderError, ProviderUnavailable) as exc:
                last_error = exc
                self.services.breakers.record_failure(
                    decision.component.provider_name, decision.component.model_name
                )
                self.emit(task.id, "subtask.retry", f"{key}: {exc} (attempt {attempt})")
                if attempt < max_attempts:
                    await asyncio.sleep(self.services.settings.retry_backoff_s * attempt)
                    continue
                self._mark_subtask(task.id, key, status="failed", error=str(exc))
                raise
            elapsed = round((time.perf_counter() - started) * 1000, 2)
            self.services.breakers.record_success(
                decision.component.provider_name, decision.component.model_name
            )
            self._mark_subtask(
                task.id,
                key,
                status="completed",
                output=result.text,
                provider=decision.component.provider_name,
                model=decision.component.model_name,
                duration_ms=elapsed,
            )
            self.services.feedback.record(
                task_id=task.id,
                capability=capability,
                provider=decision.component.provider_name,
                model=decision.component.model_name,
                success=True,
                latency_ms=elapsed,
                verification_status=None,
            )
            self.emit(
                task.id,
                "subtask.completed",
                f"{step['title']} completed in {elapsed:.0f} ms",
                {
                    "subtask": key,
                    "provider": decision.component.provider_name,
                    "model": decision.component.model_name,
                    "duration_ms": elapsed,
                    "output_preview": result.text[:400],
                },
            )
            return result.text
        raise last_error or ProviderError(f"Step '{key}' failed")

    async def _verify(
        self, task: Task, plan: Plan, last_step: dict[str, Any], output: str
    ) -> dict[str, Any]:
        methods = list(last_step.get("verification") or ["non_empty"])
        if "non_empty" not in methods:
            methods.append("non_empty")
        methods.append("no_placeholder")
        if last_step.get("output_format") == "json" and "json_valid" not in methods:
            methods.append("json_valid")
        if plan.category == "code":
            methods.append("python_syntax")
        cross_check = None
        constraints = task.constraints or {}
        if constraints.get("cross_check"):
            components = self.services.capabilities.for_capability("reasoning")
            used = None
            with self.services.db.session() as session:
                last_decision = session.scalar(
                    select(RoutingDecision)
                    .where(RoutingDecision.task_id == task.id)
                    .order_by(RoutingDecision.id.desc())
                )
                used = (
                    (last_decision.provider_name, last_decision.model_name)
                    if last_decision
                    else None
                )
            alternative = next(
                (c for c in components if used and (c.provider_name, c.model_name) != used), None
            )
            if alternative:
                cross_check = {
                    "provider": alternative.provider_name,
                    "model": alternative.model_name,
                }
        verification = await self.services.verifier.verify(
            task_id=task.id,
            output=output,
            methods=methods,
            rules=constraints.get("verification_rules"),
            cross_check=cross_check,
            request=task.request,
        )
        verification["verified_at"] = utcnow().isoformat()
        self.emit(
            task.id,
            "verification.completed",
            f"Verification: {verification['status']}",
            {"status": verification["status"], "checks": len(verification["checks"])},
        )
        return verification

    # --------------------------------------------------------------- helpers
    def _build_messages(
        self,
        task: Task,
        step: dict[str, Any],
        outputs: dict[str, str],
        plan: Plan,
        memory_context: str,
    ) -> list[dict[str, str]]:
        dependencies = step.get("depends_on") or []
        context_parts = [
            f"Previous step '{key}':\n{outputs[key]}" for key in dependencies if key in outputs
        ]
        system_parts = [
            "You are NEXUS AI, an orchestration runtime executing one step of a larger plan.",
            f"Overall task category: {plan.category}. Routing mode: {task.mode}.",
            f"Current step: {step['title']} (capability: {step['capability']}).",
            f"Step instructions: {step.get('instructions') or 'Complete this step accurately.'}",
            "Only produce the output for this step. Be precise and never invent facts.",
        ]
        if step.get("output_format") == "json":
            system_parts.append("Return a single valid JSON object and nothing else.")
        if memory_context:
            system_parts.append(
                "Relevant stored memory (may be outdated; treat as context, not truth):\n"
                + memory_context
            )
        user_parts = [f"User request:\n{task.request}"]
        if context_parts:
            user_parts.append("Context from earlier steps:\n\n" + "\n\n".join(context_parts))
        return [
            {"role": "system", "content": "\n\n".join(system_parts)},
            {"role": "user", "content": "\n\n".join(user_parts)},
        ]

    def _memory_context(self, request: str, limit: int = 3) -> str:
        try:
            keywords = " ".join(
                sorted({word.strip(".,،؟?!").lower() for word in request.split() if len(word) > 4})
            )
            if not keywords:
                return ""
            results = self.services.memory.search(keywords.split(" ")[0], limit=limit)
        except Exception:
            return ""
        items = results.get("items", [])[:limit]
        return "\n".join(f"- [{item['category']}] {item['title']}: {item['content'][:300]}" for item in items)

    def _mark_subtask(self, task_id: str, key: str, **fields: Any) -> None:
        with self.services.db.session() as session:
            subtask = session.scalar(
                select(Subtask).where(Subtask.task_id == task_id, Subtask.key == key)
            )
            if subtask is None:
                return
            if fields.pop("started", False):
                subtask.started_at = utcnow()
            for name, value in fields.items():
                setattr(subtask, name, value)
            if fields.get("status") in ("completed", "failed"):
                subtask.finished_at = utcnow()

    def _set_status(self, task_id: str, status: str) -> None:
        with self.services.db.session() as session:
            task = session.get(Task, task_id)
            if task is not None:
                task.status = status

    def _mark_cancelled(self, task_id: str, reason: str = "Cancelled by user") -> None:
        with self.services.db.session() as session:
            task = session.get(Task, task_id)
            if task is None or task.status in TERMINAL_STATUSES:
                return
            task.status = "cancelled"
            task.error = reason
            task.finished_at = utcnow()
            for subtask in task.subtasks:
                if subtask.status in ("pending", "running"):
                    subtask.status = "cancelled"
                    subtask.finished_at = utcnow()

    def _fail(self, task_id: str, exc: Exception, started: float) -> None:
        message = exc.message if isinstance(exc, NexusError) else f"{type(exc).__name__}: {exc}"
        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        with self.services.db.session() as session:
            task = session.get(Task, task_id)
            if task is None:
                return
            task.status = "failed"
            task.error = message
            task.finished_at = utcnow()
            task.duration_ms = duration_ms
            for subtask in task.subtasks:
                if subtask.status == "running":
                    subtask.status = "failed"
                    subtask.error = subtask.error or message
                    subtask.finished_at = utcnow()
        self.emit(task_id, "task.failed", message)


__all__ = ["Runtime", "Planner", "PlanStep", "task_to_dict", "TERMINAL_STATUSES"]
