"""Typed wrapper around the ``zpaqfranz`` command-line tool.

The wrapper never uses a shell.  zpaqfranz uses a conventional exit-code scheme
(``0`` success, ``1`` warnings, ``2`` errors), but an **unknown option is
silently ignored** (``00562! Unknown option ignored``, ``rc=0``).  Output is
therefore scanned for error markers in addition to the return code, and inputs
are validated before invocation.  See ``docs/ZPAQFRANZ_OPTIONS.md``.
"""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime

from .errors import (
    ArchiveError,
    CommandError,
    SftpUnsupportedError,
    ZpaqfranzNotFoundError,
)
from .proc import CommandResult, Runner, default_runner, which

# ---------------------------------------------------------------------------
# Output parsing
# ---------------------------------------------------------------------------

_VERSION_RE = re.compile(
    r"^V(?P<num>\d+)\s+(?P<date>\d{4}-\d{2}-\d{2})\s+(?P<time>\d{2}:\d{2}:\d{2})\s+"
    r"\+(?P<added>\d+)\s+-(?P<removed>\d+)\s+->\s+(?P<size>[\d.]+)\s*$"
)

_ENTRY_RE = re.compile(
    r"^(?P<date>\d{4}-\d{2}-\d{2})\s+(?P<time>\d{2}:\d{2}:\d{2})\s+"
    r"\[?\s*(?P<size>\d+)\s+(?P<ratio>\S+)\s+(?P<flag>[#+\-<>])\s+(?P<name>.+?)\s*$"
)

_ERROR_MARKERS = (
    "(with errors)",
    "zpaqfranz error",
    "password incorrect",
    "unsupported protocol",
)
_WARNING_MARKERS = ("(with warnings)", "no file found")


def _to_int(token: str) -> int:
    """Parse a zpaqfranz integer, which uses ``.`` as a thousands separator."""
    return int(token.replace(".", ""))


def has_error(text: str) -> bool:
    low = text.lower()
    return any(marker in low for marker in _ERROR_MARKERS)


def has_warning(text: str) -> bool:
    low = text.lower()
    return any(marker in low for marker in _WARNING_MARKERS)


def sftp_unsupported(text: str) -> bool:
    return "not supported" in text.lower() and "protocol" in text.lower()


def library_env(lib_dir: str | None) -> dict[str, str] | None:
    """Environment that makes a vendored libcurl findable by ``dlopen``.

    zpaqfranz loads libcurl at run time, so SFTP requires a SFTP-capable libcurl
    on the dynamic loader path.  Prepends ``lib_dir`` to ``DYLD_LIBRARY_PATH``
    (macOS) or ``LD_LIBRARY_PATH`` (Linux).
    """
    if not lib_dir:
        return None
    env = dict(os.environ)
    var = "DYLD_LIBRARY_PATH" if sys.platform == "darwin" else "LD_LIBRARY_PATH"
    existing = env.get(var)
    env[var] = os.pathsep.join([lib_dir, existing]) if existing else lib_dir
    return env


@dataclass(frozen=True, slots=True)
class Version:
    """One stored layer/version of an archive."""

    number: int
    timestamp: datetime
    added: int
    removed: int
    bytes_added: int


@dataclass(frozen=True, slots=True)
class ArchiveEntry:
    """A file or directory entry listed for a version."""

    timestamp: datetime
    size: int
    ratio: str
    flag: str
    name: str

    @property
    def is_dir(self) -> bool:
        return self.name.endswith("/") or self.ratio == "dir"


def parse_versions(text: str) -> list[Version]:
    """Extract ``V########`` lines from ``zpaqfranz i`` output."""
    versions: list[Version] = []
    for line in text.splitlines():
        match = _VERSION_RE.match(line.strip())
        if not match:
            continue
        stamp = datetime.strptime(f"{match['date']} {match['time']}", "%Y-%m-%d %H:%M:%S")
        versions.append(
            Version(
                number=int(match["num"]),
                timestamp=stamp,
                added=int(match["added"]),
                removed=int(match["removed"]),
                bytes_added=_to_int(match["size"]),
            )
        )
    return versions


def parse_entries(text: str) -> list[ArchiveEntry]:
    """Extract file lines from ``zpaqfranz l`` output."""
    entries: list[ArchiveEntry] = []
    for line in text.splitlines():
        match = _ENTRY_RE.match(line.strip())
        if not match:
            continue
        stamp = datetime.strptime(f"{match['date']} {match['time']}", "%Y-%m-%d %H:%M:%S")
        entries.append(
            ArchiveEntry(
                timestamp=stamp,
                size=_to_int(match["size"]),
                ratio=match["ratio"],
                flag=match["flag"],
                name=match["name"],
            )
        )
    return entries


# ---------------------------------------------------------------------------
# Wrapper
# ---------------------------------------------------------------------------


class Zpaqfranz:
    """Locate and drive a ``zpaqfranz`` binary."""

    def __init__(
        self,
        binary: str = "zpaqfranz",
        *,
        runner: Runner | None = None,
        lib_dir: str | os.PathLike[str] | None = None,
        env: dict[str, str] | None = None,
    ) -> None:
        resolved = binary if os.path.isabs(binary) else which(binary)
        if not resolved or not os.path.isfile(resolved):
            raise ZpaqfranzNotFoundError(
                f"zpaqfranz binary not found (looked for {binary!r}); install it or set "
                "app.zpaqfranz_path in the config"
            )
        self.binary = resolved
        self._runner = runner or default_runner
        self.lib_dir = str(lib_dir) if lib_dir else None
        self._env = env if env is not None else library_env(self.lib_dir)

    # -- internals ---------------------------------------------------------

    def _exec(
        self,
        args: Sequence[str],
        *,
        check: bool = True,
        cwd: str | None = None,
        timeout: float | None = None,
    ) -> CommandResult:
        argv = [self.binary, *args]
        result = self._runner(argv, cwd=cwd, timeout=timeout, env=self._env)
        if not check:
            return result
        # Scan text markers first so that logical failures are typed as
        # ArchiveError (a CommandError subclass) and silently-ignored options
        # are still caught; then fall back to the exit code.
        if has_error(result.output):
            raise ArchiveError(result)
        if not result.ok:
            raise CommandError(result)
        return result

    @staticmethod
    def _key_args(key: str | None) -> list[str]:
        return ["-key", key] if key else []

    @staticmethod
    def _method_args(method: str | None) -> list[str]:
        if not method:
            return []
        return [method if method.startswith("-") else f"-{method}"]

    # -- archiver ----------------------------------------------------------

    def version(self) -> str:
        """Return the zpaqfranz version banner (first non-empty line)."""
        result = self._exec(["--version"], check=False)
        for line in result.output.splitlines():
            if line.strip():
                return line.strip()
        return "unknown"

    def add(
        self,
        archive: str,
        sources: Iterable[str],
        *,
        key: str | None = None,
        method: str | None = None,
        exclude: Iterable[str] | None = None,
        extra: Sequence[str] | None = None,
        timeout: float | None = None,
    ) -> CommandResult:
        """Append a new version of ``sources`` to ``archive`` (incremental).

        ``exclude`` globs are passed as ``-not <pattern>`` so matching files and
        directories are left out of the archive.
        """
        args = ["a", str(archive), *[str(s) for s in sources]]
        for pattern in exclude or ():
            args += ["-not", str(pattern)]
        args += self._method_args(method)
        args += self._key_args(key)
        if extra:
            args += [str(a) for a in extra]
        return self._exec(args, timeout=timeout)

    def versions(
        self, archive: str, *, key: str | None = None, timeout: float | None = None
    ) -> list[Version]:
        result = self._exec(["i", str(archive), *self._key_args(key)], timeout=timeout)
        return parse_versions(result.output)

    def list_files(
        self,
        archive: str,
        *,
        key: str | None = None,
        until: int | None = None,
        timeout: float | None = None,
    ) -> list[ArchiveEntry]:
        args = ["l", str(archive)]
        if until is not None:
            args += ["-until", str(until)]
        args += self._key_args(key)
        result = self._exec(args, timeout=timeout)
        return parse_entries(result.output)

    def extract(
        self,
        archive: str,
        dest: str,
        *,
        key: str | None = None,
        until: int | None = None,
        paths: Sequence[str] | None = None,
        timeout: float | None = None,
    ) -> CommandResult:
        args = ["x", str(archive)]
        if paths:
            args += [str(p) for p in paths]
        args += ["-to", str(dest)]
        if until is not None:
            args += ["-until", str(until)]
        args += self._key_args(key)
        return self._exec(args, timeout=timeout)

    def test(
        self, archive: str, *, key: str | None = None, timeout: float | None = None
    ) -> CommandResult:
        """Deep integrity test of ``archive`` (``zpaqfranz t``)."""
        return self._exec(["t", str(archive), *self._key_args(key)], timeout=timeout)

    def repack(
        self,
        archive: str,
        spec: str,
        *,
        to: str | None = None,
        key: str | None = None,
        test: bool = False,
        force: bool = False,
        reserve: int | None = None,
        timeout: float | None = None,
    ) -> CommandResult:
        """Keep only versions selected by ``spec`` (e.g. ``7d4w12my``).

        ``test=True`` previews without writing; otherwise ``to`` receives the
        pruned archive (use ``force=True`` to replace an existing ``to``).
        """
        args = ["repack", str(archive), str(spec)]
        if to is not None:
            args += ["-to", str(to)]
        if test:
            args += ["-test"]
        if force:
            args += ["-force"]
        if reserve is not None:
            args += ["-n", str(reserve)]
        args += self._key_args(key)
        return self._exec(args, timeout=timeout)

    # -- native SFTP (optional transport) ----------------------------------

    @staticmethod
    def _sftp_conn_args(
        host: str,
        user: str,
        *,
        port: int = 22,
        identity_file: str | None = None,
        password: str | None = None,
        bandwidth: str | None = None,
    ) -> list[str]:
        args = ["-host", host, "-user", user, "-port", str(port)]
        if identity_file:
            args += ["-ssh", identity_file]
        if password:
            args += ["-password", password]
        if bandwidth:
            args += ["-bandwidth", bandwidth]
        return args

    def sftp_available(self) -> bool:
        """Probe whether the loaded libcurl supports SFTP (fast, local)."""
        try:
            self._sftp("ls", ["/"], {"host": "127.0.0.1", "user": "probe", "port": 1})
        except SftpUnsupportedError:
            return False
        except (ArchiveError, CommandError):
            return True  # the transport ran; only the connection failed
        return True

    def sftp_ls(self, remote_path: str, **conn: object) -> list[str]:
        result = self._sftp("ls", [remote_path], conn)
        return [line for line in result.output.splitlines() if line.strip()]

    def sftp_upload(self, local: str, remote: str, **conn: object) -> CommandResult:
        return self._sftp("upload", [local, remote], conn)

    def sftp_rsync(self, local: str, remote_folder: str, **conn: object) -> CommandResult:
        """Differential upload (only new bytes travel); ``force`` disables append."""
        return self._sftp("rsync", [local, remote_folder], conn)

    def sftp_verify(self, local: str, remote: str, **conn: object) -> CommandResult:
        return self._sftp("verify", [local, remote], conn)

    def sftp_size(self, remote: str, **conn: object) -> CommandResult:
        return self._sftp("size", [remote], conn)

    def sftp_mkdir(self, remote: str, **conn: object) -> CommandResult:
        return self._sftp("mkdir", [remote], conn)

    def sftp_delete(self, remote: str, **conn: object) -> CommandResult:
        return self._sftp("delete", [remote], conn)

    def _sftp(self, noun: str, positional: Sequence[str], conn: dict) -> CommandResult:
        args = ["sftp", noun, *[str(p) for p in positional]]
        args += self._sftp_conn_args(
            str(conn.get("host", "")),
            str(conn.get("user", "")),
            port=int(conn.get("port", 22)),  # type: ignore[arg-type]
            identity_file=conn.get("identity_file"),  # type: ignore[arg-type]
            password=conn.get("password"),  # type: ignore[arg-type]
            bandwidth=conn.get("bandwidth"),  # type: ignore[arg-type]
        )
        result = self._exec(args, check=False)
        if sftp_unsupported(result.output):
            raise SftpUnsupportedError(
                "the installed zpaqfranz build has no SFTP support; "
                "use the rsync transport instead"
            )
        if not result.ok or has_error(result.output):
            raise ArchiveError(result)
        return result
