"""The vendored-libcurl environment is threaded into subprocess calls."""

from __future__ import annotations

import sys

from zpaqr.proc import CommandResult
from zpaqr.zpaqfranz import Zpaqfranz, library_env

LIB_VAR = "DYLD_LIBRARY_PATH" if sys.platform == "darwin" else "LD_LIBRARY_PATH"


def test_library_env_none() -> None:
    assert library_env(None) is None


def test_library_env_sets_variable(monkeypatch) -> None:
    monkeypatch.delenv(LIB_VAR, raising=False)
    env = library_env("/opt/vendor/lib")
    assert env is not None
    assert env[LIB_VAR] == "/opt/vendor/lib"


def test_library_env_prepends(monkeypatch) -> None:
    monkeypatch.setenv(LIB_VAR, "/existing")
    env = library_env("/opt/vendor/lib")
    assert env is not None
    assert env[LIB_VAR].startswith("/opt/vendor/lib")
    assert env[LIB_VAR].endswith("/existing")


def test_engine_passes_env_to_runner() -> None:
    captured: dict[str, object] = {}

    def runner(argv, *, cwd=None, timeout=None, env=None):
        captured["env"] = env
        return CommandResult(tuple(argv), 0, "zpaqfranz v0\n", "")

    engine = Zpaqfranz("/bin/sh", runner=runner, lib_dir="/opt/vendor/lib")
    engine.version()
    env = captured["env"]
    assert isinstance(env, dict)
    assert env[LIB_VAR].startswith("/opt/vendor/lib")


def test_engine_without_lib_dir_has_no_env_override() -> None:
    captured: dict[str, object] = {}

    def runner(argv, *, cwd=None, timeout=None, env=None):
        captured["env"] = env
        return CommandResult(tuple(argv), 0, "zpaqfranz v0\n", "")

    engine = Zpaqfranz("/bin/sh", runner=runner, env=None)
    # env=None means "inherit"; library_env(None) is None only when no lib_dir.
    engine.version()
    assert captured["env"] is None
