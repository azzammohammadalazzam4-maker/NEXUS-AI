"""Feedback loop from execution outcomes.

Statistics are derived from persisted subtask rows by the router; this module
records the event trail and exposes a tuning summary. It deliberately does not
run background optimisation jobs, and it refuses to draw conclusions from tiny
samples.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sqlalchemy import case, func, select

from nexus.storage.models import Subtask

if TYPE_CHECKING:
    from nexus.services import Services

MIN_SAMPLE_SIZE = 3


class AdaptiveFeedback:
    def __init__(self, services: Services) -> None:
        self.services = services

    def record(
        self,
        *,
        task_id: str,
        capability: str,
        provider: str,
        model: str,
        success: bool,
        latency_ms: float,
        verification_status: str | None,
    ) -> None:
        self.services.audit(
            "routing.feedback",
            target=f"{provider}::{model}",
            outcome="ok" if success else "failed",
            detail={
                "task_id": task_id,
                "capability": capability,
                "latency_ms": latency_ms,
                "verification": verification_status,
            },
        )

    def summary(self) -> dict[str, Any]:
        with self.services.db.session() as session:
            rows = session.execute(
                select(
                    Subtask.capability,
                    Subtask.provider_name,
                    Subtask.model_name,
                    func.count(Subtask.id),
                    func.sum(case((Subtask.status == "completed", 1), else_=0)),
                    func.avg(Subtask.duration_ms),
                )
                .where(Subtask.status.in_(("completed", "failed")))
                .group_by(Subtask.capability, Subtask.provider_name, Subtask.model_name)
            ).all()
        entries = []
        for capability, provider, model, samples, successes, latency in rows:
            samples = int(samples or 0)
            successes = int(successes or 0)
            entries.append(
                {
                    "capability": capability,
                    "provider": provider,
                    "model": model,
                    "samples": samples,
                    "success_rate": round(successes / samples, 3) if samples else None,
                    "mean_latency_ms": round(float(latency), 1) if latency else None,
                    "confident": samples >= MIN_SAMPLE_SIZE,
                    "note": (
                        "sample size below the minimum used for routing; neutral fallback applied"
                        if samples < MIN_SAMPLE_SIZE
                        else "measured history"
                    ),
                }
            )
        entries.sort(key=lambda entry: (entry["capability"] or "", -entry["samples"]))
        return {"minimum_samples": MIN_SAMPLE_SIZE, "entries": entries}
