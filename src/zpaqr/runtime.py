"""Build the runtime objects (engine, transport) from a config.

Shared by the CLI and the web UI so they resolve the built bundle identically.
"""

from __future__ import annotations

from .config import Config, ServerConfig
from .platform import default_binary, default_lib_dir
from .transport import Transport, make_transport
from .zpaqfranz import Zpaqfranz


def build_engine(
    config: Config, *, binary: str | None = None, lib_dir: str | None = None
) -> Zpaqfranz:
    resolved_binary = binary or config.app.zpaqfranz_path
    if resolved_binary == "zpaqfranz":
        built = default_binary()
        if built is not None:
            resolved_binary = str(built)
    resolved_lib = lib_dir if lib_dir is not None else config.app.lib_dir
    if resolved_lib is None:
        detected = default_lib_dir()
        resolved_lib = str(detected) if detected is not None else None
    return Zpaqfranz(resolved_binary, lib_dir=resolved_lib)


def build_transport(config: Config, server: ServerConfig, engine: Zpaqfranz) -> Transport:
    return make_transport(server, engine)
