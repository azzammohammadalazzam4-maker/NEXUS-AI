"""Task understanding and planning.

The planner is a deterministic, rule-based classifier plus a plan template
library. It is intentionally explainable: every plan records why the category
was chosen and which alternatives scored close. It does not call a model, so
planning works fully offline and is cheap to test.

Extending planning means adding a new template in ``TEMPLATES`` or registering
one with :meth:`Planner.register_template`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from nexus.errors import ValidationFailure

CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "code": (
        "code", "bug", "refactor", "python", "javascript", "typescript", "function", "api",
        "test", "tests", "compile", "syntax", "repo", "repository", "خطأ", "كود", "برمجة",
        "اختبار", "مشروع",
    ),
    "math": ("calculate", "equation", "integral", "derivative", "sum", "probability", "رياضيات", "احسب", "معادلة"),
    "summarization": ("summarize", "summary", "tl;dr", "abstract", "لخص", "ملخص", "تلخيص"),
    "extraction": ("extract", "parse", "fields", "entities", "json from", "استخرج", "استخراج"),
    "reasoning": ("why", "compare", "trade-off", "analyze", "analyse", "reason", "قارن", "حلل", "تحليل", "لماذا"),
    "translation": ("translate", "translation", "ترجم", "ترجمة"),
    "arabic": ("بالعربية", "بالعربي", "عربي", "arabic"),
    "writing": ("write", "draft", "email", "article", "اكتب", "مقال"),
}

CAPABILITY_BY_CATEGORY = {
    "code": "coding",
    "math": "math",
    "summarization": "summarization",
    "extraction": "structured_output",
    "reasoning": "reasoning",
    "translation": "arabic",
    "arabic": "arabic",
    "writing": "general",
    "general": "general",
}


@dataclass
class PlanStep:
    key: str
    title: str
    capability: str
    depends_on: list[str] = field(default_factory=list)
    instructions: str = ""
    output_format: str = "text"
    verification: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "title": self.title,
            "capability": self.capability,
            "depends_on": self.depends_on,
            "instructions": self.instructions,
            "output_format": self.output_format,
            "verification": self.verification,
        }


@dataclass
class Plan:
    category: str
    steps: list[PlanStep]
    constraints: dict[str, Any] = field(default_factory=dict)
    confidence: float = 0.5
    scores: dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "category": self.category,
            "confidence": round(self.confidence, 3),
            "category_scores": {k: round(v, 3) for k, v in self.scores.items()},
            "constraints": self.constraints,
            "steps": [step.to_dict() for step in self.steps],
        }


TEMPLATES: dict[str, list[PlanStep]] = {
    "general": [
        PlanStep(
            key="answer",
            title="Answer the request",
            capability="general",
            instructions="Answer the user's request directly, accurately, and concisely.",
            verification=["non_empty"],
        )
    ],
    "code": [
        PlanStep(
            key="analyze",
            title="Inspect and analyze code",
            capability="coding",
            instructions=(
                "Inspect the supplied material. Identify structure, risks, and concrete issues. "
                "Cite file or symbol names only when they appear in the input."
            ),
            verification=["non_empty"],
        ),
        PlanStep(
            key="propose",
            title="Propose concrete fixes",
            capability="coding",
            depends_on=["analyze"],
            instructions=(
                "Using the previous analysis, propose specific, minimal fixes. "
                "State any assumption explicitly and never invent file contents."
            ),
            verification=["non_empty"],
        ),
        PlanStep(
            key="report",
            title="Produce the final report",
            capability="summarization",
            depends_on=["propose"],
            instructions="Combine the analysis and fixes into a structured final report.",
            verification=["non_empty"],
        ),
    ],
    "math": [
        PlanStep(
            key="solve",
            title="Solve the problem",
            capability="math",
            instructions="Solve step by step and show the reasoning and the numeric result.",
            verification=["non_empty"],
        ),
        PlanStep(
            key="check",
            title="Check the result",
            capability="reasoning",
            depends_on=["solve"],
            instructions="Re-derive the final answer independently and flag any discrepancy.",
            verification=["non_empty"],
        ),
    ],
    "summarization": [
        PlanStep(
            key="summarize",
            title="Summarize the material",
            capability="summarization",
            instructions="Summarize faithfully. Do not add facts that are not in the input.",
            verification=["non_empty"],
        )
    ],
    "extraction": [
        PlanStep(
            key="extract",
            title="Extract structured data",
            capability="structured_output",
            instructions="Return a single valid JSON object containing only extracted data.",
            output_format="json",
            verification=["json_valid"],
        )
    ],
    "reasoning": [
        PlanStep(
            key="reason",
            title="Reason about the question",
            capability="reasoning",
            instructions="Reason carefully, list assumptions, and separate facts from inference.",
            verification=["non_empty"],
        ),
        PlanStep(
            key="critique",
            title="Critique the reasoning",
            capability="reasoning",
            depends_on=["reason"],
            instructions="Review the previous reasoning and correct unsupported claims.",
            verification=["non_empty"],
        ),
    ],
    "translation": [
        PlanStep(
            key="translate",
            title="Translate the text",
            capability="arabic",
            instructions="Translate precisely, preserving meaning, names, and formatting.",
            verification=["non_empty"],
        )
    ],
    "arabic": [
        PlanStep(
            key="answer",
            title="Answer in Arabic",
            capability="arabic",
            instructions="Answer in clear Modern Standard Arabic, accurately and concisely.",
            verification=["non_empty"],
        )
    ],
    "writing": [
        PlanStep(
            key="draft",
            title="Draft the content",
            capability="general",
            instructions="Draft the requested content in the requested tone and length.",
            verification=["non_empty"],
        )
    ],
}


class Planner:
    def __init__(self) -> None:
        self.templates: dict[str, list[PlanStep]] = {k: list(v) for k, v in TEMPLATES.items()}

    def register_template(self, category: str, steps: list[PlanStep]) -> None:
        if not steps:
            raise ValidationFailure("A plan template needs at least one step")
        self._validate_dag([step.key for step in steps], {s.key: s.depends_on for s in steps})
        self.templates[category] = steps

    def classify(self, request: str) -> tuple[str, dict[str, float], float]:
        lowered = request.lower()
        scores: dict[str, float] = {}
        for category, keywords in CATEGORY_KEYWORDS.items():
            hits = sum(1 for keyword in keywords if keyword in lowered)
            if hits:
                scores[category] = float(hits)
        if not scores:
            return "general", {"general": 1.0}, 0.4
        ordered = sorted(scores.items(), key=lambda item: item[1], reverse=True)
        category, top = ordered[0]
        runner_up = ordered[1][1] if len(ordered) > 1 else 0.0
        confidence = min(0.95, 0.5 + (top - runner_up) * 0.1 + min(len(request.split()), 50) / 500)
        return category, dict(ordered), round(confidence, 3)

    def plan(
        self,
        request: str,
        *,
        mode: str = "balanced",
        constraints: dict[str, Any] | None = None,
    ) -> Plan:
        if not request or not request.strip():
            raise ValidationFailure("Task request must not be empty")
        category, scores, confidence = self.classify(request)
        steps = [self._clone(step) for step in self.templates.get(category, self.templates["general"])]
        self._validate_dag([s.key for s in steps], {s.key: s.depends_on for s in steps})
        resolved_constraints = {
            "mode": mode,
            "max_steps": len(steps),
            "privacy": "strict" if mode == "local_only" else "standard",
            **(constraints or {}),
        }
        return Plan(
            category=category,
            steps=steps,
            constraints=resolved_constraints,
            confidence=confidence,
            scores=scores,
        )

    @staticmethod
    def _clone(step: PlanStep) -> PlanStep:
        return PlanStep(
            key=step.key,
            title=step.title,
            capability=step.capability,
            depends_on=list(step.depends_on),
            instructions=step.instructions,
            output_format=step.output_format,
            verification=list(step.verification),
        )

    @staticmethod
    def _validate_dag(keys: list[str], deps: dict[str, list[str]]) -> None:
        if len(set(keys)) != len(keys):
            raise ValidationFailure("Plan contains duplicate step keys")
        for key, dependencies in deps.items():
            missing = [d for d in dependencies if d not in deps]
            if missing:
                raise ValidationFailure(
                    f"Step '{key}' depends on unknown step(s): {missing}"
                )
        state: dict[str, int] = {}

        def visit(node: str, stack: list[str]) -> None:
            if state.get(node) == 1:
                cycle = " -> ".join(stack + [node])
                raise ValidationFailure(f"Plan contains a dependency cycle: {cycle}")
            if state.get(node) == 2:
                return
            state[node] = 1
            for child in deps.get(node, []):
                visit(child, stack + [node])
            state[node] = 2

        for key in keys:
            visit(key, [])

    @staticmethod
    def execution_order(plan: Plan | dict[str, Any]) -> list[PlanStep | dict[str, Any]]:
        """Return a deterministic topological order (ties resolved by declaration order)."""
        if isinstance(plan, dict):
            steps: list[Any] = list(plan.get("steps", []))
            deps = {step["key"]: list(step.get("depends_on", [])) for step in steps}
            order: list[Any] = []
            pending = {step["key"]: step for step in steps}
        else:
            steps = list(plan.steps)
            deps = {step.key: list(step.depends_on) for step in steps}
            order = []
            pending = {step.key: step for step in steps}
        Planner._validate_dag(list(pending.keys()), deps)
        completed: set[str] = set()
        while pending:
            progress = False
            for key in list(pending.keys()):
                if all(dep in completed for dep in deps[key]):
                    order.append(pending.pop(key))
                    completed.add(key)
                    progress = True
            if not progress:  # pragma: no cover - guarded by _validate_dag
                raise ValidationFailure("Plan dependency graph cannot be resolved")
        return order


def extract_json_block(text: str) -> Any:
    """Pull the first JSON object/array out of a model response, if present."""
    import json

    candidate = text.strip()
    if candidate.startswith("```"):
        candidate = re.sub(r"^```[a-zA-Z0-9]*\n?", "", candidate)
        candidate = re.sub(r"```$", "", candidate).strip()
    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        pass
    match = re.search(r"(\{.*\}|\[.*\])", text, re.DOTALL)
    if match:
        try:
            return json.loads(match.group(1))
        except json.JSONDecodeError:
            return None
    return None
