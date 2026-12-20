"""Command-line interface for zpaqr.

Two surfaces:

* ``archive ...``  — inspect and drive a *local* ``.zpaq`` file directly.
* ``backup/restore/versions/verify/cleanup`` — act on a configured *job*,
  archiving locally and moving only the ``.zpaq`` archive to the server.
"""

from __future__ import annotations

import argparse
import sys
from datetime import UTC, datetime
from pathlib import Path

from . import __version__, packaging, zfs
from .backup import archive_path, job_key, plan_backup, remote_dir, run_backup
from .config import Config, resolve_secret
from .errors import ZpaqrError
from .platform import default_binary, default_lib_dir
from .restore import ensure_archive, list_files, list_versions, restore
from .retention import prune
from .runtime import build_engine, build_transport
from .schedule import is_due, parse_schedule
from .sshx import plan_ssh_sync, pull_ssh_files, push_ssh_files
from .state import State
from .stats import local_stats, remote_stats
from .transport import make_transport
from .zpaqfranz import Zpaqfranz

PROG = "zpaqr"
DEFAULT_CONFIG = "config/config.toml"


def _add_engine_opts(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--zpaqfranz",
        default="zpaqfranz",
        help="path to the zpaqfranz binary (default: built bundle, else PATH)",
    )
    parser.add_argument(
        "--lib-dir",
        default=None,
        help="directory with the vendored SFTP libcurl (auto-detected by default)",
    )


def _add_common(parser: argparse.ArgumentParser) -> None:
    _add_engine_opts(parser)
    parser.add_argument(
        "--key-ref",
        default=None,
        help="secret reference for the archive key, e.g. env:ZPAQR_PASSPHRASE",
    )


def _add_job(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("job", help="job name from the config")
    parser.add_argument(
        "--config", default=DEFAULT_CONFIG, help=f"config file (default: {DEFAULT_CONFIG})"
    )
    _add_engine_opts(parser)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=PROG, description=__doc__)
    parser.add_argument("--version", action="version", version=f"{PROG} {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    doctor = sub.add_parser("doctor", help="check the local environment")
    doctor.add_argument("--config", default=None, help="optional config file to validate")
    _add_engine_opts(doctor)
    doctor.set_defaults(func=_cmd_doctor)

    cfg = sub.add_parser("config", help="configuration commands")
    cfg_sub = cfg.add_subparsers(dest="config_command", required=True)
    cfg_val = cfg_sub.add_parser("validate", help="validate a config file")
    cfg_val.add_argument("path", help="path to a TOML config file")
    cfg_val.set_defaults(func=_cmd_config_validate)

    _build_archive_parser(sub)
    _build_job_parsers(sub)
    _build_ops_parsers(sub)
    return parser


def _build_ops_parsers(sub: argparse._SubParsersAction) -> None:
    stats = sub.add_parser("stats", help="local and remote filesystem statistics")
    stats.add_argument("job", nargs="?", default=None, help="job name (for remote stats)")
    stats.add_argument("--server", default=None, help="server name (instead of a job)")
    stats.add_argument("--config", default=DEFAULT_CONFIG)
    _add_engine_opts(stats)
    stats.set_defaults(func=_cmd_stats)

    ssh_sync = sub.add_parser("ssh-sync", help="plan or apply a .ssh sync with a server")
    ssh_sync.add_argument("server", help="server name from the config")
    ssh_sync.add_argument("--config", default=DEFAULT_CONFIG)
    ssh_sync.add_argument(
        "--local-dir", default=None, help="local dir (default: config ssh.local_dir)"
    )
    ssh_sync.add_argument(
        "--remote-dir", default=None, help="remote dir (default: config ssh.remote_dir)"
    )
    ssh_sync.add_argument("--include", action="append", default=None, help="glob to include")
    ssh_sync.add_argument("--exclude", action="append", default=None, help="glob to exclude")
    ssh_sync.add_argument("--push", action="store_true", help="push local -> remote")
    ssh_sync.add_argument("--pull", action="store_true", help="pull remote -> local")
    ssh_sync.add_argument("--yes", action="store_true", help="confirm changes")
    ssh_sync.set_defaults(func=_cmd_ssh_sync)


def _build_archive_parser(sub: argparse._SubParsersAction) -> None:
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


def _build_job_parsers(sub: argparse._SubParsersAction) -> None:
    backup = sub.add_parser("backup", help="run a configured backup job")
    _add_job(backup)
    backup.add_argument("--dry-run", action="store_true", help="show the plan, do nothing")
    backup.set_defaults(func=_cmd_backup)

    restore_cmd = sub.add_parser("restore", help="restore a job to a local directory")
    _add_job(restore_cmd)
    restore_cmd.add_argument("dest", help="destination directory")
    restore_cmd.add_argument("--until", type=int, default=None, help="version number")
    restore_cmd.add_argument("--path", action="append", default=None, help="limit to path(s)")
    restore_cmd.add_argument("--refresh", action="store_true", help="pull the archive first")
    restore_cmd.set_defaults(func=_cmd_restore)

    versions = sub.add_parser("versions", help="list a job's versions")
    _add_job(versions)
    versions.add_argument("--refresh", action="store_true", help="pull the archive first")
    versions.set_defaults(func=_cmd_versions)

    files = sub.add_parser("files", help="list files in a job's version")
    _add_job(files)
    files.add_argument("--until", type=int, default=None, help="version number")
    files.add_argument("--refresh", action="store_true", help="pull the archive first")
    files.set_defaults(func=_cmd_files)

    verify = sub.add_parser("verify", help="test a job's archive and compare to remote")
    _add_job(verify)
    verify.set_defaults(func=_cmd_verify)

    cleanup = sub.add_parser("cleanup", help="remove a job's remote archive")
    _add_job(cleanup)
    cleanup.add_argument("--yes", action="store_true", help="confirm deletion")
    cleanup.set_defaults(func=_cmd_cleanup)

    prune_cmd = sub.add_parser("prune", help="apply a job's retention policy")
    _add_job(prune_cmd)
    prune_cmd.add_argument("--dry-run", action="store_true", help="preview what would be kept")
    prune_cmd.set_defaults(func=_cmd_prune)

    run_due = sub.add_parser("run-due", help="run jobs whose schedule has come around")
    run_due.add_argument("--config", default=DEFAULT_CONFIG)
    run_due.add_argument("--dry-run", action="store_true", help="list due jobs, do nothing")
    run_due.set_defaults(func=_cmd_run_due)

    zfs_cmd = sub.add_parser("zfs", help="browse ZFS snapshots (read-only)")
    zfs_cmd.add_argument("server", help="server name from the config")
    zfs_cmd.add_argument("--config", default=DEFAULT_CONFIG)
    zfs_cmd.add_argument("--snapshot", default=None, help="snapshot name")
    zfs_cmd.add_argument("--path", default="", help="path inside the snapshot")
    zfs_cmd.add_argument("--download", default=None, help="download a file to this local path")
    zfs_cmd.set_defaults(func=_cmd_zfs)

    schedule = sub.add_parser("schedule", help="print a service definition for scheduled runs")
    schedule.add_argument("--config", default=DEFAULT_CONFIG)
    schedule.add_argument("--format", choices=["launchd", "systemd"], default="launchd")
    schedule.add_argument("--python", default=None, help="interpreter (default: .venv/bin/python)")
    schedule.add_argument("--interval-seconds", type=int, default=900)
    schedule.set_defaults(func=_cmd_schedule)

    serve = sub.add_parser("serve", help="run the web UI")
    serve.add_argument("--config", default=DEFAULT_CONFIG)
    serve.add_argument("--host", default=None)
    serve.add_argument("--port", type=int, default=None)
    serve.set_defaults(func=_cmd_serve)


# ---------------------------------------------------------------------------
# Shared helpers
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


def _context(args: argparse.Namespace):
    config = Config.load(args.config)
    job = config.job(args.job)
    server = config.server(job.server)
    engine = _engine(args)
    transport = make_transport(server, engine)
    return config, job, server, engine, transport


# ---------------------------------------------------------------------------
# Environment / config
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# Local archive commands
# ---------------------------------------------------------------------------


def _cmd_archive_add(args: argparse.Namespace) -> int:
    result = _engine(args).add(args.archive, args.sources, key=_key(args), method=args.method)
    print(result.output.strip())
    return 0


def _cmd_archive_versions(args: argparse.Namespace) -> int:
    _print_versions(_engine(args).versions(args.archive, key=_key(args)))
    return 0


def _cmd_archive_files(args: argparse.Namespace) -> int:
    _print_files(_engine(args).list_files(args.archive, key=_key(args), until=args.until))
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


# ---------------------------------------------------------------------------
# Job commands
# ---------------------------------------------------------------------------


def _cmd_backup(args: argparse.Namespace) -> int:
    config, job, server, engine, transport = _context(args)
    if args.dry_run:
        plan = plan_backup(config, args.job)
        print(f"plan for job {plan['job']!r} ({plan['transport']} to {plan['server']}):")
        for key, value in plan.items():
            if key != "job":
                print(f"  {key}: {value}")
        return 0

    result = run_backup(config, args.job, engine=engine, transport=transport)
    print(
        f"backup {result.job!r}: {result.versions} version(s), "
        f"{result.local_bytes} B local, {result.remote_bytes} B remote, "
        f"verified={result.verified}"
    )
    print(f"  remote: {result.remote_file}")
    return 0


def _cmd_restore(args: argparse.Namespace) -> int:
    config, _job, _server, engine, transport = _context(args)
    dest = restore(
        config,
        args.job,
        args.dest,
        engine=engine,
        transport=transport,
        until=args.until,
        paths=args.path,
        refresh=args.refresh,
    )
    print(f"restored job {args.job!r} to {dest}")
    return 0


def _cmd_versions(args: argparse.Namespace) -> int:
    config, _job, _server, engine, transport = _context(args)
    _print_versions(
        list_versions(config, args.job, engine=engine, transport=transport, refresh=args.refresh)
    )
    return 0


def _cmd_files(args: argparse.Namespace) -> int:
    config, _job, _server, engine, transport = _context(args)
    _print_files(
        list_files(
            config,
            args.job,
            engine=engine,
            transport=transport,
            until=args.until,
            refresh=args.refresh,
        )
    )
    return 0


def _cmd_verify(args: argparse.Namespace) -> int:
    config, job, server, engine, transport = _context(args)
    archive = ensure_archive(config, args.job, transport=transport, refresh=True)
    engine.test(str(archive), key=job_key(job))
    remote_file = transport.join(remote_dir(server.remote_root, job.name), archive.name)
    local_size = archive.stat().st_size
    remote_size = transport.size(remote_file)
    match = remote_size == local_size
    print(f"archive test: OK ({local_size} B)")
    print(f"remote size: {remote_size} B ({'match' if match else 'MISMATCH'})")
    return 0 if match else 1


def _cmd_prune(args: argparse.Namespace) -> int:
    config, _job, _server, engine, transport = _context(args)
    result = prune(config, args.job, engine=engine, transport=transport, dry_run=args.dry_run)
    if result.dry_run:
        print(result.output.strip())
        print(f"would keep {result.kept_versions} version(s) with spec {result.spec!r}")
    else:
        print(
            f"pruned {result.job!r}: {result.kept_versions} version(s) kept, "
            f"verified={result.verified}"
        )
    return 0


def _cmd_run_due(args: argparse.Namespace) -> int:
    config = Config.load(args.config)
    now = datetime.now(UTC)
    due: list[str] = []
    with State(config.app.state_db) as state:
        for name, job in config.jobs.items():
            if not job.schedule:
                continue
            schedule = parse_schedule(job.schedule)
            rows = state.history(name, limit=1)
            last_run = datetime.fromisoformat(rows[0]["started"]) if rows else None
            if not is_due(schedule, now=now, last_run=last_run):
                continue
            due.append(name)
            if args.dry_run:
                print(f"due: {name}")
                continue
            engine = build_engine(config)
            transport = build_transport(config, config.server(job.server), engine)
            result = run_backup(config, name, engine=engine, transport=transport)
            print(f"ran {name}: {result.versions} version(s), verified={result.verified}")
    if not due:
        print("nothing due")
    return 0


def _cmd_schedule(args: argparse.Namespace) -> int:
    config = Config.load(args.config)
    if args.format == "launchd":
        print(
            packaging.launchd_plist(
                config,
                config_path=args.config,
                python=args.python,
                interval_seconds=args.interval_seconds,
            )
        )
    else:
        print(packaging.systemd_service(config, config_path=args.config, python=args.python))
        print(packaging.systemd_timer(interval_minutes=max(1, args.interval_seconds // 60)))
    return 0


def _cmd_zfs(args: argparse.Namespace) -> int:
    config = Config.load(args.config)
    server = config.server(args.server)
    if not zfs.available(server):
        print(f"no ZFS snapshots on {server.name}")
        return 0
    if not args.snapshot:
        for name in zfs.snapshots(server):
            print(zfs.label_snapshot(name))
        return 0
    if args.download:
        local = zfs.download(server, args.snapshot, args.path, args.download)
        print(f"downloaded {args.path} -> {local}")
        return 0
    for entry in zfs.browse(server, args.snapshot, args.path):
        kind = "d" if entry.mode.startswith("d") else "-"
        print(f"{kind} {entry.size:>12}  {entry.name}")
    return 0


def _cmd_serve(args: argparse.Namespace) -> int:
    from .web import serve

    config = Config.load(args.config)
    host, _, port_text = config.app.listen.partition(":")
    host = args.host or host or "127.0.0.1"
    port = args.port or int(port_text or 8787)
    serve(config, host, port)
    return 0


def _cmd_stats(args: argparse.Namespace) -> int:
    config = Config.load(args.config)
    local = local_stats(config)
    print(f"local data_dir: {local.data_dir}")
    print(f"  staging: {_human(local.staging_bytes)}")
    print(
        f"  disk: {_human(local.disk_free)} free of {_human(local.disk_total)} "
        f"({local.disk_used_pct:.0f}% used)"
    )

    server = None
    target_dir = None
    if args.job:
        job = config.job(args.job)
        server = config.server(job.server)
        target_dir = remote_dir(server.remote_root, job.name)
    elif args.server:
        server = config.server(args.server)
        target_dir = server.remote_root
    if server is None:
        return 0

    engine = _engine(args)
    transport = make_transport(server, engine)
    stats = remote_stats(server, transport, target_dir)
    print(f"remote {server.name}: {target_dir}")
    if stats.disk:
        print(
            f"  disk: {stats.disk.avail} avail of {stats.disk.size} "
            f"({stats.disk.capacity} used, {stats.disk.filesystem})"
        )
    if stats.target_bytes is not None:
        print(f"  target: {_human(stats.target_bytes)}")
    for row in stats.quota:
        print(f"  quota {row.filesystem}: {row.blocks} used, quota {row.quota}, limit {row.limit}")
    for entry in stats.archives:
        print(f"  {entry.name}: {_human(entry.size)}")
    return 0


def _cmd_ssh_sync(args: argparse.Namespace) -> int:
    if args.push and args.pull:
        print("choose one direction: --push or --pull")
        return 2
    config = Config.load(args.config)
    server = config.server(args.server)
    local_dir = args.local_dir or config.ssh.local_dir
    remote_dir = args.remote_dir or config.ssh.remote_dir
    include = tuple(args.include) if args.include else config.ssh.include
    exclude = tuple(args.exclude) if args.exclude else config.ssh.exclude
    plan = plan_ssh_sync(server, local_dir, remote_dir, include=include, exclude=exclude)
    print(f".ssh sync plan for {server.name} ({plan.local_dir} <-> {plan.remote_dir})")
    print(f"  in sync: {len(plan.same)}")
    print(f"  to push: {plan.push}")
    print(f"  to pull: {plan.pull}")
    print(f"  conflicts (size differs): {plan.conflict}")

    if not (args.push or args.pull):
        print("plan only; pass --push or --pull (with --yes) to apply")
        return 0
    if not args.yes:
        print("refusing to change files without --yes")
        return 1
    if args.push:
        names = plan.push + plan.conflict
        if names:
            print(f"pushed: {push_ssh_files(server, local_dir, remote_dir, names)}")
        else:
            print("nothing to push")
    else:
        names = plan.pull + plan.conflict
        if names:
            print(f"pulled: {pull_ssh_files(server, local_dir, remote_dir, names)}")
        else:
            print("nothing to pull")
    return 0


def _cmd_cleanup(args: argparse.Namespace) -> int:
    config, job, server, _engine_, transport = _context(args)
    remote_file = transport.join(
        remote_dir(server.remote_root, job.name), archive_path(config, job).name
    )
    if not args.yes:
        print(f"would delete {remote_file} (pass --yes to confirm)")
        return 0
    transport.delete(remote_file)
    print(f"deleted {remote_file}")
    return 0


# ---------------------------------------------------------------------------
# Output helpers
# ---------------------------------------------------------------------------


def _human(count: int | None) -> str:
    if count is None:
        return "?"
    value = float(count)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024 or unit == "TiB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{value:.1f} TiB"


def _print_versions(versions) -> None:
    if not versions:
        print("no versions")
        return
    print(f"{'VER':>4}  {'TIMESTAMP':<19}  {'ADDED':>6}  {'REMOVED':>7}  {'BYTES':>12}")
    for version in versions:
        print(
            f"{version.number:>4}  {version.timestamp:%Y-%m-%d %H:%M:%S}  "
            f"{version.added:>6}  {version.removed:>7}  {version.bytes_added:>12}"
        )


def _print_files(entries) -> None:
    for entry in entries:
        kind = "d" if entry.is_dir else "-"
        print(f"{kind} {entry.size:>12}  {entry.flag}  {entry.name}")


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
