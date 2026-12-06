"""Verification engine.

Verification is evidence-based and explicit. A result is only VERIFIED when a
concrete check produced evidence (parsed JSON, compiled syntax, non-empty
content, matched rules). Agreement from another model is never sufficient for
VERIFIED: cross-model review is capped at PARTIALLY_VERIFIED and labelled.
"""

from __future__ import annotations

import ast
import json
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from nexus.core.planner import extract_json_block
from nexus.storage.models import VerificationReport
from nexus.utils import Timer

if TYPE_CHECKING:
    from nexus.services import Services

VERIFIED = "VERIFIED"
PARTIALLY_VERIFIED = "PARTIALLY_VERIFIED"
FAILED = "FAILED"
NOT_VERIFIED = "NOT_VERIFIED"

_STATUS_ORDER = {FAILED: 0, NOT_VERIFIED: 1, PARTIALLY_VERIFIED: 2, VERIFIED: 3}
PLACEHOLDER_PATTERNS = re.compile(
    r"\b(todo|fixme|placeholder|lorem ipsum|xxx)\b|\[insert .*?\]", re.IGNORECASE
)


@dataclass
class CheckResult:
    method: str
    status: str
    findings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    evidence: dict[str, Any] = field(default_factory=dict)
    duration_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "method": self.method,
            "status": self.status,
            "findings": self.findings,
            "errors": self.errors,
            "warnings": self.warnings,
            "evidence": self.evidence,
            "duration_ms": self.duration_ms,
        }


def combine_status(results: list[CheckResult]) -> str:
    if not results:
        return NOT_VERIFIED
    if any(r.status == FAILED for r in results):
        return FAILED
    statuses = {r.status for r in results}
    if statuses == {VERIFIED}:
        return VERIFIED
    if VERIFIED in statuses or PARTIALLY_VERIFIED in statuses:
        return PARTIALLY_VERIFIED
    return NOT_VERIFIED


class VerificationEngine:
    def __init__(self, services: Services) -> None:
        self.services = services

    # ------------------------------------------------------------- individual
    def check_non_empty(self, output: str) -> CheckResult:
        with Timer() as timer:
            words = len(output.split())
            if not output.strip():
                return CheckResult(
                    method="non_empty",
                    status=FAILED,
                    errors=["Output is empty"],
                    duration_ms=timer.elapsed_ms,
                )
            status = VERIFIED if words >= 3 else PARTIALLY_VERIFIED
            warnings = [] if words >= 3 else ["Output is very short"]
            return CheckResult(
                method="non_empty",
                status=status,
                findings=[f"{words} words produced"],
                warnings=warnings,
                evidence={"words": words, "characters": len(output)},
                duration_ms=timer.elapsed_ms,
            )

    def check_json(self, output: str) -> CheckResult:
        with Timer() as timer:
            value = extract_json_block(output)
            if value is None:
                return CheckResult(
                    method="json_valid",
                    status=FAILED,
                    errors=["Response does not contain a parsable JSON value"],
                    duration_ms=timer.elapsed_ms,
                )
            return CheckResult(
                method="json_valid",
                status=VERIFIED,
                findings=[f"Parsed JSON of type {type(value).__name__}"],
                evidence={"keys": sorted(value) if isinstance(value, dict) else None},
                duration_ms=timer.elapsed_ms,
            )

    def check_python_syntax(self, output: str) -> CheckResult:
        blocks = re.findall(r"```(?:python|py)?\n(.*?)```", output, re.DOTALL)
        with Timer() as timer:
            if not blocks:
                return CheckResult(
                    method="python_syntax",
                    status=NOT_VERIFIED,
                    findings=["No Python code block found"],
                    duration_ms=timer.elapsed_ms,
                )
            errors: list[str] = []
            for index, block in enumerate(blocks, start=1):
                try:
                    ast.parse(block)
                except SyntaxError as exc:
                    errors.append(f"Block {index}: {exc.msg} (line {exc.lineno})")
            return CheckResult(
                method="python_syntax",
                status=FAILED if errors else VERIFIED,
                findings=[f"{len(blocks)} Python block(s) parsed"],
                errors=errors,
                evidence={"blocks": len(blocks)},
                duration_ms=timer.elapsed_ms,
            )

    def check_placeholder_free(self, output: str) -> CheckResult:
        with Timer() as timer:
            matches = sorted({m.group(0).lower() for m in PLACEHOLDER_PATTERNS.finditer(output)})
            if matches:
                return CheckResult(
                    method="no_placeholder",
                    status=PARTIALLY_VERIFIED,
                    warnings=[f"Placeholder text present: {', '.join(matches)}"],
                    evidence={"matches": matches},
                    duration_ms=timer.elapsed_ms,
                )
            return CheckResult(
                method="no_placeholder",
                status=VERIFIED,
                findings=["No placeholder markers detected"],
                duration_ms=timer.elapsed_ms,
            )

    def check_rules(self, output: str, rules: dict[str, Any]) -> CheckResult:
        """Rule checks: ``must_include``, ``must_not_include``, ``regex``, ``min_words``."""
        with Timer() as timer:
            errors: list[str] = []
            findings: list[str] = []
            lowered = output.lower()
            for needle in rules.get("must_include", []):
                if needle.lower() not in lowered:
                    errors.append(f"Missing required text: {needle}")
                else:
                    findings.append(f"Found required text: {needle}")
            for needle in rules.get("must_not_include", []):
                if needle.lower() in lowered:
                    errors.append(f"Contains forbidden text: {needle}")
            for pattern in rules.get("regex", []):
                if not re.search(pattern, output):
                    errors.append(f"Pattern not matched: {pattern}")
                else:
                    findings.append(f"Pattern matched: {pattern}")
            min_words = rules.get("min_words")
            if isinstance(min_words, int) and len(output.split()) < min_words:
                errors.append(f"Only {len(output.split())} words, minimum is {min_words}")
            return CheckResult(
                method="rules",
                status=FAILED if errors else VERIFIED,
                findings=findings,
                errors=errors,
                duration_ms=timer.elapsed_ms,
            )

    async def check_cross_model(
        self, output: str, *, reviewer_provider: str, reviewer_model: str, request: str
    ) -> CheckResult:
        """Optional second-model review. Agreement alone caps at PARTIALLY_VERIFIED."""
        with Timer() as timer:
            try:
                result = await self.services.call_model(
                    provider_name=reviewer_provider,
                    model_name=reviewer_model,
                    messages=[
                        {
                            "role": "system",
                            "content": (
                                "You are a strict reviewer. Reply with JSON only: "
                                '{"issues": ["..."], "verdict": "agree"|"disagree"}. '
                                "Only list concrete factual or logical problems."
                            ),
                        },
                        {
                            "role": "user",
                            "content": f"Original request:\n{request}\n\nAnswer to review:\n{output}",
                        },
                    ],
                    temperature=0.0,
                    timeout_s=60,
                )
            except Exception as exc:  # provider failures are verification warnings, not crashes
                return CheckResult(
                    method="cross_model_review",
                    status=NOT_VERIFIED,
                    warnings=[f"Reviewer unavailable: {exc}"],
                    duration_ms=timer.elapsed_ms,
                )
            parsed = extract_json_block(result.text) or {}
            issues = parsed.get("issues") if isinstance(parsed, dict) else None
            if issues:
                return CheckResult(
                    method="cross_model_review",
                    status=PARTIALLY_VERIFIED,
                    warnings=[str(issue) for issue in issues][:10],
                    evidence={"reviewer": f"{reviewer_provider}::{reviewer_model}", "issues": issues},
                    duration_ms=timer.elapsed_ms,
                )
            return CheckResult(
                method="cross_model_review",
                status=PARTIALLY_VERIFIED,
                findings=[
                    "Reviewer reported no issues. Model agreement is not evidence of correctness, "
                    "so the status is capped at PARTIALLY_VERIFIED."
                ],
                evidence={"reviewer": f"{reviewer_provider}::{reviewer_model}"},
                duration_ms=timer.elapsed_ms,
            )

    # ------------------------------------------------------------------ suite
    async def verify(
        self,
        *,
        task_id: str,
        output: str,
        methods: list[str],
        subtask_key: str | None = None,
        rules: dict[str, Any] | None = None,
        cross_check: dict[str, str] | None = None,
        request: str = "",
    ) -> dict[str, Any]:
        results: list[CheckResult] = []
        for method in methods:
            if method == "non_empty":
                results.append(self.check_non_empty(output))
            elif method == "json_valid":
                results.append(self.check_json(output))
            elif method == "python_syntax":
                results.append(self.check_python_syntax(output))
            elif method == "no_placeholder":
                results.append(self.check_placeholder_free(output))
            elif method == "rules" and rules:
                results.append(self.check_rules(output, rules))
            else:
                results.append(
                    CheckResult(
                        method=method,
                        status=NOT_VERIFIED,
                        warnings=[f"No implementation for verification method '{method}'"],
                    )
                )
        if cross_check:
            results.append(
                await self.check_cross_model(
                    output,
                    reviewer_provider=cross_check["provider"],
                    reviewer_model=cross_check["model"],
                    request=request,
                )
            )
        overall = combine_status(results)
        self.persist(task_id, subtask_key, results)
        return {
            "status": overall,
            "checks": [r.to_dict() for r in results],
            "verified_at": None,
        }

    def persist(self, task_id: str, subtask_key: str | None, results: list[CheckResult]) -> None:
        with self.services.db.session() as session:
            for result in results:
                session.add(
                    VerificationReport(
                        task_id=task_id,
                        subtask_key=subtask_key,
                        method=result.method,
                        status=result.status,
                        findings=result.findings,
                        errors=result.errors,
                        warnings=result.warnings,
                        evidence=result.evidence,
                        duration_ms=result.duration_ms,
                    )
                )

    def history(self, task_id: str) -> list[dict[str, Any]]:
        from sqlalchemy import select

        with self.services.db.session() as session:
            rows = session.scalars(
                select(VerificationReport)
                .where(VerificationReport.task_id == task_id)
                .order_by(VerificationReport.id)
            ).all()
            return [
                {
                    "method": row.method,
                    "status": row.status,
                    "findings": row.findings,
                    "errors": row.errors,
                    "warnings": row.warnings,
                    "evidence": row.evidence,
                    "duration_ms": row.duration_ms,
                    "subtask_key": row.subtask_key,
                }
                for row in rows
            ]
