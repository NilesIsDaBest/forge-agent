from __future__ import annotations

import shlex
import subprocess
import sys
import time
from pathlib import Path

from forge_agent.schemas import ExecutionResult, GeneratedFile


class SandboxSecurityError(ValueError):
    """Raised when a generated file attempts to escape the sandbox directory."""


class Sandbox:
    """Isolated workspace manager with path-traversal protection and timed test execution."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def resolve_safe_path(self, relative_path: str) -> Path:
        clean = relative_path.strip().lstrip("/\\")
        target = (self.root / clean).resolve()
        if target != self.root and self.root not in target.parents:
            raise SandboxSecurityError(f"Path escapes sandbox: {relative_path}")
        return target

    def write_files(self, files: list[GeneratedFile]) -> list[Path]:
        written: list[Path] = []
        for f in files:
            target = self.resolve_safe_path(f.path)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(f.content, encoding="utf-8")
            written.append(target)
        return written

    def read_all_files(self) -> dict[str, str]:
        snapshot: dict[str, str] = {}
        for path in sorted(self.root.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts and ".pytest_cache" not in path.parts:
                rel = path.relative_to(self.root).as_posix()
                snapshot[rel] = path.read_text(encoding="utf-8", errors="replace")
        return snapshot

    def run_verification(self, command: str = "pytest -q", timeout_seconds: int = 30) -> ExecutionResult:
        parts = shlex.split(command)
        if not parts:
            raise SandboxSecurityError("Empty verification command.")

        # Enforce allowlisted Python test runners only.
        if parts[0] == "pytest":
            parts = [sys.executable, "-m", "pytest", *parts[1:]]
        elif parts[0] in ("python", "python3") and len(parts) >= 3 and parts[1] == "-m" and parts[2] in ("pytest", "unittest"):
            parts = [sys.executable, *parts[1:]]
        else:
            raise SandboxSecurityError(f"Disallowed verification command: {command}")

        t0 = time.perf_counter()
        proc = subprocess.run(
            parts,
            cwd=self.root,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
        )
        duration_ms = int((time.perf_counter() - t0) * 1000)
        return ExecutionResult(
            command=command,
            exit_code=proc.returncode,
            stdout=proc.stdout,
            stderr=proc.stderr,
            duration_ms=duration_ms,
        )

