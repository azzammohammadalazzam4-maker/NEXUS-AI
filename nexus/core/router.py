"""Adaptive intelligence router.

Routing is a transparent weighted score over normalized, documented inputs.
Unknown measurements are never replaced by invented numbers: each component
carries ``known=False`` and a documented neutral fallback, and the explanation
returned with every decision lists the fallbacks that were used.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import case, func, select

from nexus.core.capabilities import Component
from nexus.errors import NoRouteAvailable
from nexus.logging_setup import get_logger
from nexus.storage.models import BenchmarkResult, Subtask
from nexus.utils import clamp, utcnow

if TYPE_CHECKING:
    from nexus.services import Services

logger = get_logger(__name__)

DEFAULT_WEIGHTS: dict[str, float] = {
    "capability": 0.12,
    "reliability": 0.24,
    "benchmark": 0.18,
    "availability": 0.14,
    "latency": 0.12,
    "cost": 0.10,
    "resource": 0.10,
}

MODE_WEIGHTS: dict[str, dict[str, float]] = {
    "balanced": DEFAULT_WEIGHTS,
    "fast": {"capability": 0.10, "reliability": 0.18, "benchmark": 0.08, "availability": 0.14,
             "latency": 0.38, "cost": 0.06, "resource": 0.06},
    "quality": {"capability": 0.14, "reliability": 0.22, "benchmark": 0.36, "availability": 0.10,
                "latency": 0.06, "cost": 0.06, "resource": 0.06},
    "low_resource": {"capability": 0.10, "reliability": 0.18, "benchmark": 0.10, "availability": 0.12,
                     "latency": 0.10, "cost": 0.10, "resource": 0.30},
    "cost_efficient": {"capability": 0.10, "reliability": 0.18, "benchmark": 0.10, "availability": 0.12,
                       "latency": 0.10, "cost": 0.34, "resource": 0.06},
    "local_only": DEFAULT_WEIGHTS,
    "cloud_only": DEFAULT_WEIGHTS,
    "user_defined": DEFAULT_WEIGHTS,
}

MODES = tuple(MODE_WEIGHTS)


@dataclass
class ModelStats:
    samples: int = 0
    successes: int = 0
    avg_latency_ms: float | None = None
    benchmark_score: float | None = None
    benchmark_samples: int = 0

    @property
    def success_rate(self) -> float | None:
        if self.samples < 3:
            return None
        return self.successes / self.samples


@dataclass
class ScoreCard:
    component: Component
    total: float
    parts: dict[str, dict[str, Any]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.component.provider_name,
            "model": self.component.model_name,
            "score": round(self.total, 4),
            "components": self.parts,
        }


@dataclass
class RoutingDecision:
    component: Component
    score: float
    explanation: dict[str, Any]
    candidates: list[ScoreCard]

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.component.provider_name,
            "model": self.component.model_name,
            "score": round(self.score, 4),
            "explanation": self.explanation,
            "candidates": [
                {"provider": c.component.provider_name, "model": c.component.model_name,
                 "score": round(c.total, 4)}
                for c in self.candidates
            ],
        }


class Router:
    def __init__(self, services: Services) -> None:
        self.services = services

    # ------------------------------------------------------------ statistics
    def stats_for(self, components: list[Component], capability: str) -> dict[str, ModelStats]:
        """Historical and benchmark statistics for each candidate model.

        Benchmarks are matched by model name because providers are interchangeable
        for the same model id; the pairing is stored in the result rows.
        """
        stats: dict[str, ModelStats] = {
            f"{c.provider_name}::{c.model_name}": ModelStats() for c in components
        }
        if not components:
            return stats
        with self.services.db.session() as session:
            rows = session.execute(
                select(
                    Subtask.provider_name,
                    Subtask.model_name,
                    func.count(Subtask.id),
                    func.sum(case((Subtask.status == "completed", 1), else_=0)),
                    func.avg(Subtask.duration_ms),
                )
                .where(Subtask.status.in_(("completed", "failed")), Subtask.capability == capability)
                .group_by(Subtask.provider_name, Subtask.model_name)
            ).all()
            for provider_name, model_name, total, successes, avg_latency in rows:
                key = f"{provider_name}::{model_name}"
                if key not in stats:
                    continue
                stats[key] = ModelStats(
                    samples=int(total or 0),
                    successes=int(successes or 0),
                    avg_latency_ms=float(avg_latency) if avg_latency is not None else None,
                )
            bench_rows = session.execute(
                select(
                    BenchmarkResult.model_name,
                    func.avg(BenchmarkResult.score),
                    func.count(BenchmarkResult.id),
                )
                .where(BenchmarkResult.category == capability)
                .group_by(BenchmarkResult.model_name)
            ).all()
            for model_name, avg_score, count in bench_rows:
                for key, entry in stats.items():
                    if key.endswith(f"::{model_name}") and entry.benchmark_samples == 0:
                        entry.benchmark_score = float(avg_score) if avg_score is not None else None
                        entry.benchmark_samples = int(count or 0)
        return stats

    # ---------------------------------------------------------------- policy
    def resolve_policy(self, mode: str, weights: dict[str, float] | None = None) -> dict[str, Any]:
        if mode not in MODE_WEIGHTS:
            raise NoRouteAvailable(
                f"Unknown routing mode '{mode}'", details={"modes": list(MODES)}
            )
        base = dict(MODE_WEIGHTS[mode])
        if weights:
            for key, value in weights.items():
                if key in base and isinstance(value, (int, float)):
                    base[key] = float(value)
        total = sum(base.values()) or 1.0
        return {"mode": mode, "weights": {k: round(v / total, 4) for k, v in base.items()}}

    def candidate_components(
        self, capability: str, mode: str, constraints: dict[str, Any] | None = None
    ) -> list[Component]:
        constraints = constraints or {}
        components = self.services.capabilities.for_capability(capability)
        if mode == "local_only" or constraints.get("privacy") == "strict":
            components = [c for c in components if c.is_local]
        if mode == "cloud_only":
            components = [c for c in components if not c.is_local]
        if constraints.get("provider"):
            components = [c for c in components if c.provider_name == constraints["provider"]]
        if constraints.get("model"):
            components = [c for c in components if c.model_name == constraints["model"]]
        if constraints.get("exclude_cloud"):
            components = [c for c in components if c.is_local]
        return [c for c in components if not self.services.breakers.is_open(c.provider_name, c.model_name)]

    # ---------------------------------------------------------------- routing
    def route(
        self,
        capability: str,
        *,
        mode: str = "balanced",
        constraints: dict[str, Any] | None = None,
        weights: dict[str, float] | None = None,
    ) -> RoutingDecision:
        policy = self.resolve_policy(mode, weights)
        components = self.candidate_components(capability, mode, constraints)
        if not components:
            raise NoRouteAvailable(
                f"No execution component available for capability '{capability}'",
                details={
                    "capability": capability,
                    "mode": mode,
                    "hint": "Register a provider, discover models, and grant them this capability.",
                },
            )
        stats = self.stats_for(components, capability)
        resources = self.services.resources.snapshot()
        total_ram_gb = resources.get("ram_total_gb") or 0.0
        latencies = [
            s.avg_latency_ms for s in stats.values() if s.avg_latency_ms and s.avg_latency_ms > 0
        ]
        max_latency = max(latencies) if latencies else None
        cost_rates = [
            (c.cost_input_per_1k or 0.0) + (c.cost_output_per_1k or 0.0) for c in components
        ]
        max_cost = max(cost_rates) if any(cost_rates) else None

        cards: list[ScoreCard] = []
        for component in components:
            stat = stats.get(f"{component.provider_name}::{component.model_name}") or ModelStats()
            parts: dict[str, dict[str, Any]] = {}

            # capability fit: hard filter already passed; report specificity
            parts["capability"] = self._part(
                1.0, True, "declared capability match", weight=policy["weights"]["capability"]
            )

            # reliability
            rate = stat.success_rate
            parts["reliability"] = self._part(
                rate if rate is not None else 0.55,
                rate is not None,
                (
                    f"{stat.successes}/{stat.samples} successful runs for this capability"
                    if rate is not None
                    else f"insufficient history ({stat.samples} samples, minimum 3); neutral fallback 0.55"
                ),
                weight=policy["weights"]["reliability"],
            )

            # benchmark
            bench = stat.benchmark_score
            parts["benchmark"] = self._part(
                clamp(bench) if bench is not None else 0.5,
                bench is not None,
                (
                    f"mean benchmark score {bench:.3f} over {stat.benchmark_samples} case(s)"
                    if bench is not None
                    else "no benchmark data for this capability; neutral fallback 0.5"
                ),
                weight=policy["weights"]["benchmark"],
            )

            # availability
            availability_map = {"available": 1.0, "unknown": 0.6, "unavailable": 0.0}
            availability = availability_map.get(component.availability, 0.5)
            parts["availability"] = self._part(
                availability,
                component.availability == "available",
                f"availability is {component.availability}",
                weight=policy["weights"]["availability"],
            )

            # latency
            if stat.avg_latency_ms and max_latency and not component.is_local:
                latency_score = clamp(1.0 - (stat.avg_latency_ms / max_latency) * 0.8)
                latency_known = True
                latency_note = f"observed mean latency {stat.avg_latency_ms:.0f} ms"
            elif component.is_local:
                latency_score = 0.7
                latency_known = False
                latency_note = "local inference latency not measured yet; neutral fallback 0.7"
            else:
                latency_score = 0.5
                latency_known = False
                latency_note = "no latency samples; neutral fallback 0.5"
            parts["latency"] = self._part(
                latency_score, latency_known, latency_note, weight=policy["weights"]["latency"]
            )

            # cost
            if component.is_local:
                parts["cost"] = self._part(
                    1.0, True, "local execution: no metered API cost", weight=policy["weights"]["cost"]
                )
            else:
                rate_total = (component.cost_input_per_1k or 0.0) + (component.cost_output_per_1k or 0.0)
                if max_cost and rate_total:
                    cost_score = clamp(1.0 - (rate_total / max_cost) * 0.9)
                    cost_note = f"configured price {rate_total:.6f} per 1k tokens (input+output)"
                    cost_known = True
                else:
                    cost_score = 0.5
                    cost_note = "pricing not configured for this provider; neutral fallback 0.5"
                    cost_known = False
                parts["cost"] = self._part(
                    cost_score, cost_known, cost_note, weight=policy["weights"]["cost"]
                )

            # resource fit
            if component.params_billions and total_ram_gb:
                needed = component.params_billions * 0.75
                fits = clamp((total_ram_gb - self.services.settings.min_free_ram_gb) / max(needed, 0.1))
                resource_note = (
                    f"~{component.params_billions:.1f}B parameters vs {total_ram_gb:.1f} GB system RAM"
                )
                resource_known = True
            else:
                fits = 0.6
                resource_note = "model size or memory unknown; neutral fallback 0.6"
                resource_known = False
            parts["resource"] = self._part(
                fits, resource_known, resource_note, weight=policy["weights"]["resource"]
            )

            total = sum(part["contribution"] for part in parts.values())
            cards.append(ScoreCard(component=component, total=total, parts=parts))

        cards.sort(key=lambda card: card.total, reverse=True)
        best = cards[0]
        explanation = {
            "mode": mode,
            "capability": capability,
            "weights": policy["weights"],
            "constraints": constraints or {},
            "selected": f"{best.component.provider_name}::{best.component.model_name}",
            "reason": self._summarize(best),
            "components": best.parts,
            "unknown_inputs": [k for k, v in best.parts.items() if not v["known"]],
            "candidate_count": len(cards),
            "decided_at": utcnow().isoformat(),
        }
        logger.info(
            "routed capability=%s mode=%s to %s score=%.3f",
            capability, mode, explanation["selected"], best.total,
        )
        return RoutingDecision(
            component=best.component, score=best.total, explanation=explanation, candidates=cards
        )

    @staticmethod
    def _part(value: float, known: bool, note: str, *, weight: float) -> dict[str, Any]:
        normalized = clamp(value)
        return {
            "value": round(normalized, 4),
            "known": known,
            "note": note,
            "weight": weight,
            "contribution": round(normalized * weight, 6),
        }

    @staticmethod
    def _summarize(card: ScoreCard) -> str:
        strongest = max(card.parts.items(), key=lambda item: item[1]["contribution"])
        unknown = [key for key, part in card.parts.items() if not part["known"]]
        reason = (
            f"Highest weighted score ({card.total:.3f}); strongest factor: "
            f"{strongest[0]} ({strongest[1]['note']})."
        )
        if unknown:
            reason += f" Fallback inputs used for: {', '.join(unknown)}."
        return reason


class CircuitBreaker:
    """Simple per-(provider, model) circuit breaker for failing endpoints."""

    def __init__(self, threshold: int = 3, cooldown_s: float = 30.0) -> None:
        self.threshold = threshold
        self.cooldown = timedelta(seconds=cooldown_s)
        self._failures: dict[str, int] = {}
        self._opened_at: dict[str, Any] = {}

    @staticmethod
    def _key(provider: str, model: str) -> str:
        return f"{provider}::{model}"

    def is_open(self, provider: str, model: str) -> bool:
        key = self._key(provider, model)
        opened = self._opened_at.get(key)
        if not opened:
            return False
        if utcnow() - opened > self.cooldown:
            self.reset(provider, model)
            return False
        return True

    def record_failure(self, provider: str, model: str) -> None:
        key = self._key(provider, model)
        self._failures[key] = self._failures.get(key, 0) + 1
        if self._failures[key] >= self.threshold:
            self._opened_at[key] = utcnow()

    def record_success(self, provider: str, model: str) -> None:
        self.reset(provider, model)

    def reset(self, provider: str, model: str) -> None:
        key = self._key(provider, model)
        self._failures.pop(key, None)
        self._opened_at.pop(key, None)

    def state(self) -> dict[str, str]:
        now = utcnow()
        return {
            key: (
                "open"
                if opened and now - opened <= self.cooldown
                else "closed"
            )
            for key, opened in self._opened_at.items()
        }
