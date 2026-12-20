"""Configuration loading, validation, and secret resolution.

Configuration is TOML (``tomllib`` in the standard library).  Secrets are never
stored inline: ``key_ref`` and ``password_ref`` point at an environment variable
or a file that holds the value.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .errors import ConfigError

# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class AppConfig:
    listen: str = "127.0.0.1:8787"
    data_dir: str = "./staging"
    state_db: str = "./run/zpaqr.db"
    zpaqfranz_path: str = "zpaqfranz"
    # Directory holding the vendored SFTP-capable libcurl (dist/<target>/lib).
    # When empty, the built bundle for the current platform is auto-detected.
    lib_dir: str | None = None


@dataclass(frozen=True, slots=True)
class ServerConfig:
    name: str
    host: str
    user: str
    port: int = 22
    identity_file: str | None = None
    known_hosts: str | None = None
    remote_root: str = "."
    zfs: bool = False
    password_ref: str | None = None
    bandwidth: str | None = None
    transport: str = "sftp"  # sftp | rsync | local


@dataclass(frozen=True, slots=True)
class JobConfig:
    name: str
    server: str
    sources: tuple[str, ...] = ()
    exclude: tuple[str, ...] = ()
    method: str | None = None
    encrypt: bool = False
    key_ref: str | None = None
    retention: str | None = None
    schedule: str | None = None
    # Remove the remote archive right after a run (useful for test jobs).
    ephemeral: bool = False


@dataclass(frozen=True, slots=True)
class SshConfig:
    """Defaults for the `.ssh` sync (see `zpaqr ssh-sync`)."""

    local_dir: str = "~/.ssh"
    remote_dir: str = ".ssh"
    # Only server-relevant files by default; private keys are opt-in.
    include: tuple[str, ...] = ("authorized_keys", "config", "known_hosts", "*.pub")
    exclude: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Config:
    app: AppConfig = field(default_factory=AppConfig)
    ssh: SshConfig = field(default_factory=SshConfig)
    servers: dict[str, ServerConfig] = field(default_factory=dict)
    jobs: dict[str, JobConfig] = field(default_factory=dict)

    # -- loading -----------------------------------------------------------

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Config:
        app = AppConfig(**_pick(data.get("app", {}), AppConfig))
        ssh = SshConfig(
            **_pick(
                data.get("ssh", {}), SshConfig, coerce={"include": tuple, "exclude": tuple}
            )
        )
        servers = {
            entry["name"]: ServerConfig(**_pick(entry, ServerConfig))
            for entry in data.get("servers", [])
        }
        jobs = {
            entry["name"]: JobConfig(
                **_pick(entry, JobConfig, coerce={"sources": tuple, "exclude": tuple})
            )
            for entry in data.get("jobs", [])
        }
        config = cls(app=app, ssh=ssh, servers=servers, jobs=jobs)
        config.validate()
        return config

    @classmethod
    def load(cls, path: str | os.PathLike[str]) -> Config:
        p = Path(path).expanduser()
        if not p.is_file():
            raise ConfigError(f"config file not found: {p}")
        try:
            with p.open("rb") as handle:
                data = tomllib.load(handle)
        except tomllib.TOMLDecodeError as exc:
            raise ConfigError(f"invalid TOML in {p}: {exc}") from exc
        return cls.from_dict(data)

    # -- validation --------------------------------------------------------

    def validate(self) -> None:
        for job in self.jobs.values():
            if job.server not in self.servers:
                raise ConfigError(
                    f"job {job.name!r} references unknown server {job.server!r}"
                )
            if not job.sources:
                raise ConfigError(f"job {job.name!r} has no sources")
            if job.encrypt and not job.key_ref:
                raise ConfigError(
                    f"job {job.name!r} sets encrypt=true but has no key_ref"
                )
        for server in self.servers.values():
            if not server.host or not server.user:
                raise ConfigError(f"server {server.name!r} needs host and user")

    # -- lookups -----------------------------------------------------------

    def job(self, name: str) -> JobConfig:
        try:
            return self.jobs[name]
        except KeyError:
            raise ConfigError(f"unknown job {name!r}") from None

    def server(self, name: str) -> ServerConfig:
        try:
            return self.servers[name]
        except KeyError:
            raise ConfigError(f"unknown server {name!r}") from None


def _pick(
    data: dict[str, Any],
    target: type,
    *,
    coerce: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Keep only the keys ``target`` declares, applying optional coercions."""
    coerce = coerce or {}
    allowed = set(target.__dataclass_fields__)  # type: ignore[attr-defined]
    unknown = set(data) - allowed
    if unknown:
        raise ConfigError(
            f"unknown keys for {target.__name__}: {', '.join(sorted(unknown))}"
        )
    out: dict[str, Any] = {}
    for key, value in data.items():
        out[key] = coerce[key](value) if key in coerce else value
    return out


# ---------------------------------------------------------------------------
# Secret resolution
# ---------------------------------------------------------------------------

SECRET_SCHEMES = ("env:", "file:", "keychain:", "prompt:")


def resolve_secret(ref: str | None, *, allow_prompt: bool = True) -> str | None:
    """Resolve a secret reference to its value.

    Supported schemes::

        env:VARNAME       read the environment variable VARNAME
        file:/path        read the file (trailing newline stripped)
        keychain:NAME     read from the macOS keychain (security(1))
        prompt:LABEL      ask interactively (only when allow_prompt)
    """
    if ref is None:
        return None
    if ":" not in ref:
        raise ConfigError(
            f"secret reference {ref!r} must use one of: {', '.join(SECRET_SCHEMES)}"
        )
    scheme, _, target = ref.partition(":")
    if scheme == "env":
        value = os.environ.get(target)
        if value is None:
            raise ConfigError(f"environment variable {target!r} is not set")
        return value
    if scheme == "file":
        path = Path(target).expanduser()
        if not path.is_file():
            raise ConfigError(f"secret file not found: {path}")
        return path.read_text(encoding="utf-8").rstrip("\n")
    if scheme == "keychain":
        from .proc import run

        result = run(
            ["security", "find-generic-password", "-w", "-s", target], check=False
        )
        if not result.ok:
            raise ConfigError(f"keychain item {target!r} not found")
        return result.stdout.rstrip("\n")
    if scheme == "prompt":
        if not allow_prompt:
            raise ConfigError(f"secret {ref!r} requires interactive input")
        import getpass

        return getpass.getpass(f"{target or 'passphrase'}: ")
    raise ConfigError(f"unsupported secret scheme {scheme!r}")
