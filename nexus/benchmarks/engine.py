"""Benchmark engine: runs suites against concrete models and stores results."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sqlalchemy import func, select

from nexus.benchmarks.evaluators import evaluate
from nexus.benchmarks.suites import get_suite, list_suites
from nexus.errors import NotFoundError, ValidationFailure
from nexus.logging_setup import get_logger
from nexus.storage.models import BenchmarkResult
from nexus.utils import new_id, utcnow

if TYPE_CHECKING:
    from nexus.services import Services

logger = get_logger(__name__)


class BenchmarkEngine:
    def __init__(self, services: Services) -> None:
        self.services = services

    def suites(self) -> list[dict[str, Any]]:
        return list_suites()

    async def run(
        self,
        *,
        suite_name: str = "core-v1",
        model_ids: list[int] | None = None,
        category: str | None = None,
        limit_models: int = 5,
    ) -> dict[str, Any]:
        try:
            suite = get_suite(suite_name)
        except KeyError as exc:
            raise NotFoundError(
                f"Unknown benchmark suite '{suite_name}'",
                details={"available": [s["name"] for s in list_suites()]},
            ) from exc
        components = self.services.capabilities.components()
        if model_ids:
            components = [c for c in components if c.model_id in set(model_ids)]
        else:
            components = [c for c in components if c.availability != "unavailable"]
        if not components:
            raise ValidationFailure(
                "No models available for benchmarking. Register a provider and discover models first."
            )
        components = components[: max(1, limit_models)]
        cases = suite["cases"]
        if category:
            cases = [case for case in cases if case["category"] == category]
        if not cases:
            raise ValidationFailure(f"Suite '{suite_name}' has no cases in category '{category}'")

        run_id = new_id("bench_")
        started = utcnow()
        results: list[dict[str, Any]] = []
        errors: list[dict[str, str]] = []
        for component in components:
            for case in cases:
                try:
                    response = await self.services.call_model(
                        provider_name=component.provider_name,
                        model_name=component.model_name,
                        messages=[
                            {
                                "role": "system",
                                "content": (
                                    "You are being evaluated. Follow the instruction exactly. "
                                    "Do not add explanations unless explicitly requested."
                                ),
                            },
                            {"role": "user", "content": case["prompt"]},
                        ],
                        temperature=0.0,
                        timeout_s=self.services.settings.subtask_timeout_s,
                    )
                except Exception as exc:
                    errors.append(
                        {
                            "provider": component.provider_name,
                            "model": component.model_name,
                            "case": case["id"],
                            "error": str(exc),
                        }
                    )
                    continue
                score, methodology, detail = evaluate(case, response.text)
                results.append(
                    {
                        "provider": component.provider_name,
                        "model": component.model_name,
                        "case": case["id"],
                        "category": case["category"],
                        "methodology": methodology,
                        "score": score,
                        "passed": score >= 0.99,
                        "output": response.text[:4000],
                        "detail": detail,
                        "latency_ms": response.latency_ms,
                    }
                )
                with self.services.db.session() as session:
                    session.add(
                        BenchmarkResult(
                            run_id=run_id,
                            suite=suite["name"],
                            suite_version=suite["version"],
                            case_id=case["id"],
                            category=case["category"],
                            provider_name=component.provider_name,
                            model_name=component.model_name,
                            methodology=methodology,
                            score=score,
                            passed=score >= 0.99,
                            output=response.text[:4000],
                            detail=detail,
                            latency_ms=response.latency_ms,
                        )
                    )
        summary = self._summarize(results)
        self.services.audit(
            "benchmark.run",
            target=suite_name,
            detail={"models": len(components), "cases": len(cases), "failures": len(errors)},
        )
        return {
            "run_id": run_id,
            "suite": suite["name"],
            "suite_version": suite["version"],
            "started_at": started,
            "finished_at": utcnow(),
            "methodology": sorted({case["methodology"] for case in cases}),
            "results": results,
            "summary": summary,
            "errors": errors,
        }

    @staticmethod
    def _summarize(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
        grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for result in results:
            grouped.setdefault((result["provider"], result["model"]), []).append(result)
        summary = []
        for (provider, model), items in grouped.items():
            latencies = [r["latency_ms"] for r in items if r.get("latency_ms")]
            summary.append(
                {
                    "provider": provider,
                    "model": model,
                    "cases": len(items),
                    "mean_score": round(sum(r["score"] for r in items) / len(items), 4),
                    "passed": sum(1 for r in items if r["passed"]),
                    "mean_latency_ms": round(sum(latencies) / len(latencies), 1) if latencies else None,
                }
            )
        summary.sort(key=lambda entry: entry["mean_score"], reverse=True)
        return summary

    def results(
        self,
        *,
        suite: str | None = None,
        model: str | None = None,
        category: str | None = None,
        limit: int = 200,
    ) -> dict[str, Any]:
        with self.services.db.session() as session:
            statement = select(BenchmarkResult)
            count_statement = select(func.count(BenchmarkResult.id))
            for stmt in (statement, count_statement):
                pass
            conditions = []
            if suite:
                conditions.append(BenchmarkResult.suite == suite)
            if model:
                conditions.append(BenchmarkResult.model_name == model)
            if category:
                conditions.append(BenchmarkResult.category == category)
            for condition in conditions:
                statement = statement.where(condition)
                count_statement = count_statement.where(condition)
            total = session.scalar(count_statement) or 0
            rows = session.scalars(
                statement.order_by(BenchmarkResult.created_at.desc()).limit(limit)
            ).all()
            comparisons = session.execute(
                select(
                    BenchmarkResult.model_name,
                    BenchmarkResult.category,
                    func.avg(BenchmarkResult.score),
                    func.avg(BenchmarkResult.latency_ms),
                    func.count(BenchmarkResult.id),
                ).group_by(BenchmarkResult.model_name, BenchmarkResult.category)
            ).all()
            return {
                "total": total,
                "items": [
                    {
                        "id": row.id,
                        "run_id": row.run_id,
                        "suite": row.suite,
                        "case_id": row.case_id,
                        "category": row.category,
                        "provider": row.provider_name,
                        "model": row.model_name,
                        "methodology": row.methodology,
                        "score": row.score,
                        "passed": row.passed,
                        "output": row.output,
                        "detail": row.detail,
                        "latency_ms": row.latency_ms,
                        "created_at": row.created_at,
                    }
                    for row in rows
                ],
                "comparison": [
                    {
                        "model": model_name,
                        "category": category_name,
                        "mean_score": round(float(mean or 0.0), 4),
                        "mean_latency_ms": round(float(latency), 1) if latency else None,
                        "samples": int(samples or 0),
                    }
                    for model_name, category_name, mean, latency, samples in comparisons
                ],
            }
