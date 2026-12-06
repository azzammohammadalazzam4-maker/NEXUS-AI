"""Security policies: filesystem roots and command allowlists.

All filesystem access performed by tools goes through :class:`PathPolicy`,
which resolves symlinks before checking containment and therefore blocks
path traversal (``../``) and absolute-path escapes.
"""

from __future__ import annotations

import re
from pathlib import Path

from nexus.errors import PolicyError

SHELL_METACHARACTERS = re.compile(r"[;&|`$><\n\r]")


class PathPolicy:
    def __init__(self, roots: list[Path]) -> None:
        self.roots = [root.resolve() for root in roots]

    def check(self, candidate: str | Path) -> Path:
        path = Path(candidate).expanduser()
        if not path.is_absolute():
            path = (self.roots[0] / path)
        try:
            resolved = path.resolve()
        except OSError as exc:  # pragma: no cover
            raise PolicyError(f"Path cannot be resolved: {candidate}") from exc
        for root in self.roots:
            if resolved == root or root in resolved.parents:
                return resolved
        raise PolicyError(
            "Path is outside the allowed roots",
            details={"path": str(candidate), "allowed_roots": [str(r) for r in self.roots]},
        )

    def is_allowed(self, candidate: str | Path) -> bool:
        try:
            self.check(candidate)
            return True
        except PolicyError:
            return False

    def describe(self) -> list[str]:
        return [str(root) for root in self.roots]


class CommandPolicy:
    """Allowlist-based command validation.

    NEXUS never runs AI-produced text through a shell. Commands are passed as
    argument vectors, the executable must be on the allowlist, and any shell
    metacharacter immediately rejects the command.
    """

    def __init__(self, allowed_executables: list[str], enabled: bool = False) -> None:
        self.allowed = {name.lower() for name in allowed_executables}
        self.enabled = enabled

    def validate(self, argv: list[str]) -> list[str]:
        if not self.enabled:
            raise PolicyError(
                "Command execution is disabled. Set NEXUS_ALLOW_COMMAND_EXECUTION=true to enable it."
            )
        if not argv:
            raise PolicyError("Empty command")
        executable = Path(argv[0]).name.lower()
        if executable not in self.allowed:
            raise PolicyError(
                "Executable is not on the allowlist",
                details={"executable": executable, "allowed": sorted(self.allowed)},
            )
        for arg in argv:
            if SHELL_METACHARACTERS.search(arg):
                raise PolicyError("Shell metacharacters are not allowed in command arguments")
        return argv

    def describe(self) -> dict:
        return {"enabled": self.enabled, "allowed_executables": sorted(self.allowed)}
