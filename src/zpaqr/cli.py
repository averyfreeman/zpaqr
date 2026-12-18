"""Command-line interface for zpaqr.

Phase 1 surface: inspect and drive ``zpaqfranz`` archives locally, validate the
config, and run environment diagnostics.  Backup/transport/web commands arrive
in later phases.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .config import Config, resolve_secret
from .errors import ZpaqrError
from .platform import default_binary, default_lib_dir
from .zpaqfranz import Zpaqfranz

PROG = "zpaqr"


def _add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--zpaqfranz",
        default="zpaqfranz",
        help="path to the zpaqfranz binary (default: found on PATH)",
    )
    parser.add_argument(
        "--key-ref",
        default=None,
        help="secret reference for the archive key, e.g. env:ZPAQR_PASSPHRASE",
    )
    parser.add_argument(
        "--lib-dir",
        default=None,
        help="directory with the vendored SFTP libcurl (auto-detected by default)",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=PROG, description=__doc__)
    parser.add_argument("--version", action="version", version=f"{PROG} {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    # doctor ---------------------------------------------------------------
    doctor = sub.add_parser("doctor", help="check the local environment")
    doctor.add_argument("--config", default=None, help="optional config file to validate")
    doctor.add_argument(
        "--zpaqfranz",
        default="zpaqfranz",
        help="path to the zpaqfranz binary (default: found on PATH)",
    )
    doctor.set_defaults(func=_cmd_doctor)

    # config validate ------------------------------------------------------
    cfg = sub.add_parser("config", help="configuration commands")
    cfg_sub = cfg.add_subparsers(dest="config_command", required=True)
    cfg_val = cfg_sub.add_parser("validate", help="validate a config file")
    cfg_val.add_argument("path", help="path to a TOML config file")
    cfg_val.set_defaults(func=_cmd_config_validate)

    # archive --------------------------------------------------------------
    arch = sub.add_parser("archive", help="work with a local .zpaq archive")
    arch_sub = arch.add_subparsers(dest="archive_command", required=True)

    add = arch_sub.add_parser("add", help="append a new version of sources")
    add.add_argument("archive")
    add.add_argument("sources", nargs="+")
    add.add_argument("--method", default=None, help="zpaqfranz method, e.g. m5")
    _add_common(add)
    add.set_defaults(func=_cmd_archive_add)

    versions = arch_sub.add_parser("versions", help="list stored versions")
    versions.add_argument("archive")
    _add_common(versions)
    versions.set_defaults(func=_cmd_archive_versions)

    files = arch_sub.add_parser("files", help="list files in a version")
    files.add_argument("archive")
    files.add_argument("--until", type=int, default=None, help="version number")
    _add_common(files)
    files.set_defaults(func=_cmd_archive_files)

    extract = arch_sub.add_parser("extract", help="extract a version or paths")
    extract.add_argument("archive")
    extract.add_argument("dest")
    extract.add_argument("--until", type=int, default=None, help="version number")
    extract.add_argument("--path", action="append", default=None, help="limit to path(s)")
    _add_common(extract)
    extract.set_defaults(func=_cmd_archive_extract)

    test = arch_sub.add_parser("test", help="deep integrity test")
    test.add_argument("archive")
    _add_common(test)
    test.set_defaults(func=_cmd_archive_test)

    return parser


# ---------------------------------------------------------------------------
# Command implementations
# ---------------------------------------------------------------------------


def _key(args: argparse.Namespace) -> str | None:
    return resolve_secret(getattr(args, "key_ref", None))


def _engine(args: argparse.Namespace) -> Zpaqfranz:
    binary = args.zpaqfranz
    if binary == "zpaqfranz":
        built = default_binary()
        if built is not None:
            binary = str(built)
    lib_dir = getattr(args, "lib_dir", None)
    if lib_dir is None:
        detected = default_lib_dir()
        lib_dir = str(detected) if detected is not None else None
    return Zpaqfranz(binary, lib_dir=lib_dir)


def _cmd_doctor(args: argparse.Namespace) -> int:
    print(f"{PROG} {__version__}")
    print(f"python: {sys.version.split()[0]} ({sys.executable})")
    try:
        engine = _engine(args)
        print(f"zpaqfranz: {engine.version()} ({engine.binary})")
        print(f"libcurl dir: {engine.lib_dir or '(system)'}")
        print(f"sftp: {'available' if engine.sftp_available() else 'unavailable'}")
    except ZpaqrError as exc:
        print(f"zpaqfranz: ERROR — {exc}")
        return 1
    if args.config:
        try:
            Config.load(args.config)
            print(f"config: OK ({args.config})")
        except ZpaqrError as exc:
            print(f"config: ERROR — {exc}")
            return 1
    return 0


def _cmd_config_validate(args: argparse.Namespace) -> int:
    config = Config.load(args.path)
    print(
        f"OK: {len(config.servers)} server(s), {len(config.jobs)} job(s) "
        f"in {Path(args.path).expanduser()}"
    )
    return 0


def _cmd_archive_add(args: argparse.Namespace) -> int:
    result = _engine(args).add(
        args.archive, args.sources, key=_key(args), method=args.method
    )
    print(result.output.strip())
    return 0


def _cmd_archive_versions(args: argparse.Namespace) -> int:
    versions = _engine(args).versions(args.archive, key=_key(args))
    if not versions:
        print("no versions")
        return 0
    print(f"{'VER':>4}  {'TIMESTAMP':<19}  {'ADDED':>6}  {'REMOVED':>7}  {'BYTES':>12}")
    for version in versions:
        print(
            f"{version.number:>4}  {version.timestamp:%Y-%m-%d %H:%M:%S}  "
            f"{version.added:>6}  {version.removed:>7}  {version.bytes_added:>12}"
        )
    return 0


def _cmd_archive_files(args: argparse.Namespace) -> int:
    entries = _engine(args).list_files(args.archive, key=_key(args), until=args.until)
    for entry in entries:
        kind = "d" if entry.is_dir else "-"
        print(f"{kind} {entry.size:>12}  {entry.flag}  {entry.name}")
    return 0


def _cmd_archive_extract(args: argparse.Namespace) -> int:
    result = _engine(args).extract(
        args.archive, args.dest, key=_key(args), until=args.until, paths=args.path
    )
    print(result.output.strip())
    return 0


def _cmd_archive_test(args: argparse.Namespace) -> int:
    result = _engine(args).test(args.archive, key=_key(args))
    print(result.output.strip())
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except ZpaqrError as exc:
        print(f"{PROG}: error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:  # pragma: no cover - interactive
        print(f"{PROG}: interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
