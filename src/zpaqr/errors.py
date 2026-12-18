"""Typed exception hierarchy for zpaqr."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .proc import CommandResult


class ZpaqrError(Exception):
    """Base class for every error raised by zpaqr."""


class ConfigError(ZpaqrError):
    """The configuration is missing, malformed, or internally inconsistent."""


class ZpaqfranzNotFoundError(ZpaqrError):
    """The ``zpaqfranz`` binary could not be located on ``PATH``."""


class CommandError(ZpaqrError):
    """An external command exited with a non-zero status."""

    def __init__(self, result: CommandResult, message: str | None = None) -> None:
        self.result = result
        self.message = message or f"command failed ({result.returncode}): {result.pretty()}"
        super().__init__(self.message)


class ArchiveError(CommandError):
    """zpaqfranz reported a logical failure (wrong key, corrupt archive, ...).

    Raised when the output carries an error marker (e.g. ``password incorrect``,
    ``(with errors)``), which also catches failures zpaqfranz would otherwise
    report with ``rc=0`` (an ignored option).
    """


class TransportError(ZpaqrError):
    """A remote transfer or SSH operation failed."""


class SftpUnsupportedError(TransportError):
    """The installed zpaqfranz build was compiled without SFTP support."""
