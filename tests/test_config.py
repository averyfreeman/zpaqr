"""Config loading, validation, and secret resolution."""

from __future__ import annotations

import textwrap

import pytest

from zpaqr.config import Config, resolve_secret
from zpaqr.errors import ConfigError

VALID = textwrap.dedent(
    """
    [app]
    listen = "127.0.0.1:9000"
    data_dir = "./staging"

    [[servers]]
    name = "rsync.net"
    host = "rsync.example.net"
    user = "user1234"
    identity_file = "./secrets/rsync.net/id_ed25519"
    remote_root = "/home/user/backups"
    zfs = true

    [[jobs]]
    name = "home-docs"
    server = "rsync.net"
    sources = ["~/Documents"]
    encrypt = true
    key_ref = "env:ZPAQR_PASSPHRASE"
    """
)


def _write(tmp_path, text: str):
    path = tmp_path / "config.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_load_valid(tmp_path) -> None:
    config = Config.load(_write(tmp_path, VALID))
    assert config.app.listen == "127.0.0.1:9000"
    assert config.servers["rsync.net"].zfs is True
    assert config.jobs["home-docs"].sources == ("~/Documents",)
    assert config.jobs["home-docs"].encrypt is True


def test_unknown_job_server_rejected(tmp_path) -> None:
    bad = VALID.replace('server = "rsync.net"', 'server = "nope"')
    with pytest.raises(ConfigError, match="unknown server"):
        Config.load(_write(tmp_path, bad))


def test_encrypt_requires_key_ref(tmp_path) -> None:
    bad = VALID.replace('key_ref = "env:ZPAQR_PASSPHRASE"\n', "")
    with pytest.raises(ConfigError, match="no key_ref"):
        Config.load(_write(tmp_path, bad))


def test_unknown_key_rejected(tmp_path) -> None:
    bad = VALID.replace("listen = ", "listne = ")
    with pytest.raises(ConfigError, match="unknown keys"):
        Config.load(_write(tmp_path, bad))


def test_resolve_env_secret(monkeypatch) -> None:
    monkeypatch.setenv("ZPAQR_TEST", "s3cret")
    assert resolve_secret("env:ZPAQR_TEST") == "s3cret"


def test_resolve_env_secret_missing(monkeypatch) -> None:
    monkeypatch.delenv("ZPAQR_MISSING", raising=False)
    with pytest.raises(ConfigError, match="not set"):
        resolve_secret("env:ZPAQR_MISSING")


def test_resolve_file_secret(tmp_path) -> None:
    secret = tmp_path / "pass"
    secret.write_text("hunter2\n", encoding="utf-8")
    assert resolve_secret(f"file:{secret}") == "hunter2"


def test_resolve_requires_scheme() -> None:
    with pytest.raises(ConfigError, match="must use one of"):
        resolve_secret("plaintext")
