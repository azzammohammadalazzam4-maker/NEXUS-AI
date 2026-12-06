"""Benchmark suites.

Every case declares its evaluation methodology. Cases are deliberately small and
deterministic so results are reproducible; they measure instruction following
and formatting as much as knowledge, which the reports state explicitly.
"""

from __future__ import annotations

from typing import Any

SUITE_VERSION = "1.0"

SUITES: dict[str, dict[str, Any]] = {
    "core-v1": {
        "name": "core-v1",
        "version": SUITE_VERSION,
        "description": (
            "Nine short cases covering arithmetic, reasoning, coding, summarization, "
            "extraction, structured output, instruction following, Arabic and English. "
            "Scores are relative indicators from a small deterministic suite, not a "
            "general capability benchmark."
        ),
        "cases": [
            {
                "id": "math-arithmetic",
                "category": "math",
                "methodology": "exact",
                "prompt": "What is 17 * 23? Reply with the number only.",
                "expected": "391",
            },
            {
                "id": "math-equation",
                "category": "math",
                "methodology": "exact",
                "prompt": "Solve for x: 2x + 6 = 18. Reply with the value of x only.",
                "expected": "6",
            },
            {
                "id": "reasoning-syllogism",
                "category": "reasoning",
                "methodology": "rule",
                "prompt": (
                    "All engineers use logic. Sara is an engineer. Does Sara use logic? "
                    "Answer Yes or No first, then one sentence."
                ),
                "rules": {"must_include": ["yes"]},
            },
            {
                "id": "coding-even",
                "category": "coding",
                "methodology": "rule",
                "prompt": (
                    "Write a Python function named is_even(n) that returns True when n is even. "
                    "Return only a fenced python code block."
                ),
                "rules": {"regex": [r"def\s+is_even", r"return"], "must_include": ["def is_even"]},
            },
            {
                "id": "summarization-short",
                "category": "summarization",
                "methodology": "rule",
                "prompt": (
                    "Summarize in one sentence: 'NEXUS routes tasks to models. It records "
                    "execution history. It verifies results before reporting them.'"
                ),
                "rules": {"min_words": 4, "must_include": ["nexus"]},
            },
            {
                "id": "extraction-person",
                "category": "extraction",
                "methodology": "rule",
                "prompt": (
                    "Extract the name and age as JSON with keys name and age: "
                    "'Omar is 34 years old.' Return JSON only."
                ),
                "rules": {"regex": [r'"name"', r'"age"', r"34"], "must_include": ["omar"]},
            },
            {
                "id": "structured-status",
                "category": "structured_output",
                "methodology": "rule",
                "prompt": 'Return exactly this JSON object and nothing else: {"status": "ok"}',
                "rules": {"regex": [r'\{\s*"status"\s*:\s*"ok"\s*\}']},
            },
            {
                "id": "arabic-sentence",
                "category": "arabic",
                "methodology": "rule",
                "prompt": "اكتب جملة واحدة قصيرة بالعربية عن الذكاء الاصطناعي.",
                "rules": {"regex": [r"[\u0600-\u06FF]{3,}"], "min_words": 3},
            },
            {
                "id": "instruction-pong",
                "category": "instruction_following",
                "methodology": "exact",
                "prompt": "Reply with exactly one word: PONG",
                "expected": "PONG",
            },
        ],
    }
}


def get_suite(name: str) -> dict[str, Any]:
    if name not in SUITES:
        raise KeyError(name)
    return SUITES[name]


def list_suites() -> list[dict[str, Any]]:
    return [
        {
            "name": suite["name"],
            "version": suite["version"],
            "description": suite["description"],
            "case_count": len(suite["cases"]),
            "categories": sorted({case["category"] for case in suite["cases"]}),
        }
        for suite in SUITES.values()
    ]
