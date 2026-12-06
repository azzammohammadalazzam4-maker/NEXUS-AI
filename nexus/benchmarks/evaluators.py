"""Benchmark evaluators.

Three methodologies are supported and always recorded with the result:
``exact`` (normalized string equality), ``rule`` (regex / required text / length),
and ``model_judged`` (a second model scores the answer; clearly labelled as
subjective and never used for routing unless the operator opts in).
"""

from __future__ import annotations

import re
from typing import Any


def normalize(text: str) -> str:
    cleaned = text.strip().lower()
    cleaned = re.sub(r"```[a-zA-Z0-9]*", "", cleaned)
    cleaned = re.sub(r"[^\w\u0600-\u06FF.+-]+", " ", cleaned)
    return " ".join(cleaned.split())


def evaluate_exact(output: str, expected: str) -> tuple[float, dict[str, Any]]:
    normalized = normalize(output)
    target = normalize(expected)
    passed = normalized == target or normalized.startswith(target + " ") or target in normalized.split()
    return (1.0 if passed else 0.0), {"normalized": normalized, "expected": target, "passed": passed}


def evaluate_rule(output: str, rules: dict[str, Any]) -> tuple[float, dict[str, Any]]:
    output = output or ""
    checks: list[dict[str, Any]] = []
    lowered = output.lower()
    for needle in rules.get("must_include", []):
        ok = needle.lower() in lowered
        checks.append({"check": f"includes:{needle}", "passed": ok})
    for pattern in rules.get("regex", []):
        ok = re.search(pattern, output, re.IGNORECASE | re.DOTALL) is not None
        checks.append({"check": f"regex:{pattern}", "passed": ok})
    min_words = rules.get("min_words")
    if isinstance(min_words, int):
        checks.append({"check": f"min_words:{min_words}", "passed": len(output.split()) >= min_words})
    max_words = rules.get("max_words")
    if isinstance(max_words, int):
        checks.append({"check": f"max_words:{max_words}", "passed": len(output.split()) <= max_words})
    if not checks:
        return 0.0, {"checks": [], "passed": False, "reason": "no rules configured"}
    score = sum(1 for check in checks if check["passed"]) / len(checks)
    return round(score, 4), {"checks": checks, "passed": score == 1.0}


def evaluate_model_judged(judgment: str) -> tuple[float, dict[str, Any]]:
    match = re.search(r"(10|[0-9])(?:\s*/\s*10)?", judgment or "")
    if not match:
        return 0.0, {"raw": judgment, "reason": "judge did not return a score"}
    score = int(match.group(1)) / 10
    return round(score, 4), {
        "raw": judgment,
        "methodology_note": "model_judged scores are subjective and labelled as such",
    }


def evaluate(case: dict[str, Any], output: str) -> tuple[float, str, dict[str, Any]]:
    methodology = case.get("methodology", "rule")
    if methodology == "exact":
        score, detail = evaluate_exact(output, str(case.get("expected", "")))
    elif methodology == "rule":
        score, detail = evaluate_rule(output, case.get("rules", {}))
    else:
        score, detail = evaluate_model_judged(output)
    return score, methodology, detail
