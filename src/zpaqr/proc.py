"""Thin, shell-free process runner shared by every zpaqr subsystem.

Stability policy (PLAN.md §3.1): external programs are always invoked with an
argument list via :func:`subprocess.run`.  ``shell=True`` is never used, so no
quoting, globbing, or environment expansion can leak in from a shell.
"""

from __future__ import annotations

import shutil
import subprocess
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from .errors import CommandError


@dataclass(slots=True)
class CommandResult:
    """Outcome of a single external command invocation."""

    argv: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str
    duration_s: float = 0.0

    @property
    def output(self) -> str:
        """Combined stdout and stderr (stderr appended when distinct)."""
        if self.stderr and self.stderr not in self.stdout:
            return f"{self.stdout}\n{self.stderr}"
        return self.stdout

    @property
    def ok(self) -> bool:
        return self.returncode == 0

    def pretty(self) -> str:
        """A compact, single-line summary suitable for logs."""
        return f"{' '.join(self.argv)} (rc={self.returncode})"


class Runner(Protocol):
    """Callable that executes an argv and returns a :class:`CommandResult`."""

    def __call__(
        self,
        argv: Sequence[str],
        *,
        cwd: str | None = ...,
        timeout: float | None = ...,
        env: dict[str, str] | None = ...,
    ) -> CommandResult: ...


def default_runner(
    argv: Sequence[str],
    *,
    cwd: str | None = None,
    timeout: float | None = None,
    env: dict[str, str] | None = None,
) -> CommandResult:
    """Run ``argv`` without a shell and capture UTF-8 output."""
    start = time.monotonic()
    completed = subprocess.run(  # noqa: S603 - argv list, shell=False by design
        list(argv),
        cwd=cwd,
        timeout=timeout,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return CommandResult(
        argv=tuple(argv),
        returncode=completed.returncode,
        stdout=completed.stdout or "",
        stderr=completed.stderr or "",
        duration_s=time.monotonic() - start,
    )


def run(
    argv: Sequence[str],
    *,
    cwd: str | None = None,
    timeout: float | None = None,
    check: bool = True,
    env: dict[str, str] | None = None,
) -> CommandResult:
    """Run ``argv`` with :func:`default_runner`, optionally raising on failure."""
    result = default_runner(argv, cwd=cwd, timeout=timeout, env=env)
    if check and not result.ok:
        raise CommandError(result)
    return result


def which(program: str) -> str | None:
    """Resolve ``program`` to an absolute path, or ``None`` when absent."""
    return shutil.which(program)
