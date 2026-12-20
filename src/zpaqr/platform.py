"""Platform detection and discovery of the vendored zpaqfranz bundle.

The build (``build/build.py``) produces ``dist/<target>/{bin,lib}``.  At run
time we look for the bundle matching the current platform so that a freshly
built zpaqfranz and its SFTP-capable libcurl are used automatically.
"""

from __future__ import annotations

import os
import platform as _platform
import sys
from pathlib import Path

_MACHINE_ALIASES = {"amd64": "x86_64", "arm64": "aarch64"}


def target_triple() -> str | None:
    """Return the build target name for the running platform, if known."""
    machine = _MACHINE_ALIASES.get(_platform.machine().lower(), _platform.machine().lower())
    if sys.platform == "darwin":
        return {"aarch64": "aarch64-darwin", "x86_64": "x86_64-darwin"}.get(machine)
    if sys.platform.startswith("linux"):
        return {"x86_64": "x86_64-linux-gnu", "aarch64": "aarch64-linux-gnu"}.get(machine)
    return None


def repo_root() -> Path:
    """The project root: ``$ZPAQR_HOME`` when set, else the repository root.

    Installed packages set ``ZPAQR_HOME`` to the directory that holds ``dist/``
    (e.g. ``/usr/lib/zpaqr``), so the built runtime is found regardless of where
    the Python package itself lives.
    """
    override = os.environ.get("ZPAQR_HOME")
    if override:
        return Path(override).expanduser()
    return Path(__file__).resolve().parents[2]


def bundle_dir(root: Path | None = None, triple: str | None = None) -> Path | None:
    """Return ``dist/<target>`` for the current platform when it exists."""
    name = triple or target_triple()
    if not name:
        return None
    candidate = (root or repo_root()) / "dist" / name
    return candidate if candidate.is_dir() else None


def default_lib_dir(root: Path | None = None) -> Path | None:
    """Return the vendored ``lib/`` directory for the current platform."""
    bundle = bundle_dir(root)
    if bundle is None:
        return None
    lib = bundle / "lib"
    return lib if lib.is_dir() else None


def default_binary(root: Path | None = None) -> Path | None:
    """Return the built zpaqfranz binary for the current platform, if present."""
    bundle = bundle_dir(root)
    if bundle is None:
        return None
    exe = bundle / "bin" / "zpaqfranz"
    return exe if exe.is_file() else None
