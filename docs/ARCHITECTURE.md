# Architecture

`zpaqr` is a local-first backup tool for rsync.net (and any non-interactive SSH
server). Everything runs on the client; the only thing that lives on the server
is the `.zpaq` archive (plus `.ssh` sync artifacts). See `PLAN.md` for the full
plan and `docs/ZPAQFRANZ_OPTIONS.md` / `docs/BUILD.md` for the runtime decisions.

## Components

```
config.toml ─┐
             ▼
  ┌─────────────────────── zpaqr (Python, .venv) ───────────────────────┐
  │                                                                     │
  │  cli.py ──► backup.py ──► zpaqfranz.py ──► zpaqfranz (built binary) │
  │     │          │                                    │               │
  │     │          ├── transport.py ────────────────┐   │               │
  │     │          │     • LocalTransport           │   │               │
  │     │          │     • SftpTransport ───────────┼───┘ (dlopen libcurl)│
  │     │          │     • RsyncTransport           │   │               │
  │     │          │                                │   │               │
  │     │          └── state.py (SQLite)            │   │               │
  │     │                                           │   │               │
  │     ├── restore.py  (list/extract versions)     │   │               │
  │     ├── retention.py (repack pruning)           │   │               │
  │     ├── sshx.py  ──► ssh/scp (restricted shell) ┼───┘               │
  │     ├── stats.py (df/du + archive sizes)        │                   │
  │     ├── zfs.py   (.zfs/snapshot browsing)       │                   │
  │     ├── schedule.py / packaging.py              │                   │
  │     └── web/ (stdlib HTTP UI + JobRunner)       │                   │
  └─────────────────────────────────────────────────┼───────────────────┘
                                                     ▼
                          rsync.net: ~/backups/<job>/<job>.zpaq
                                     ~/.zfs/snapshot/<name>/…
                                     ~/.ssh/{authorized_keys,…}
```

## Modules

| Module | Responsibility |
|---|---|
| `proc.py` | Shell-free `subprocess` runner (`CommandResult`, `Runner`). |
| `zpaqfranz.py` | Typed wrapper: `add`/`versions`/`list_files`/`extract`/`test`/`repack` + SFTP verbs; output parsers. |
| `errors.py` | Typed exception hierarchy. |
| `config.py` | TOML loading/validation; secret resolution (`env:`/`file:`/`keychain:`/`prompt:`). |
| `platform.py` | Detect the build target and find `dist/<target>/{bin,lib}`. |
| `runtime.py` | Build the engine + transport from a config (shared by CLI and web). |
| `transport.py` | `Transport` protocol; local, native-SFTP, and rsync backends. |
| `backup.py` | `run_backup`: archive → push → verify → record. |
| `restore.py` | Pull if needed; list versions/files; extract. |
| `retention.py` | `repack`-based version pruning. |
| `sshx.py` | Remote shell/scp over the restricted shell; `.ssh` sync. |
| `stats.py` | Local disk/staging and remote `df`/`du`/archive stats. |
| `zfs.py` | Read-only `.zfs/snapshot` browsing with a traversal guard. |
| `schedule.py` | Schedule parsing and due-time logic. |
| `packaging.py` | Generate launchd/systemd definitions. |
| `state.py` | SQLite run history. |
| `web/` | Stdlib HTTP UI and background `JobRunner`. |
| `cli.py` | Command-line entry point. |

## Data flow: a backup run

1. `run_backup` resolves the key (`key_ref`), validates sources, and appends a
   new version with `zpaqfranz a` (dedup + incremental inside one archive).
2. `transport.mkdir` + `transport.push` send the archive. With `SftpTransport`
   this is `zpaqfranz sftp rsync`, so **only the bytes appended since the last
   run travel**.
3. `transport.verify` compares the local and remote archive; a mismatch fails
   the run.
4. The run is recorded in SQLite.

## Key design decisions

- **Everything local except the `.zpaq` file.** No server-side agent.
- **Subprocess-first, shell-free.** External programs are called with argv
  lists; shell scripts are bootstrap-only (PLAN.md §3.1).
- **Self-contained runtime.** `zpaqfranz` and a minimal SFTP `libcurl` are built
  from pinned sources per target; the runtime prepends the bundle's `lib/` to
  the dynamic loader path (`docs/BUILD.md`).
- **Native SFTP is primary, rsync is the fallback.** zpaqfranz has no SFTP
  download verb, so `SftpTransport.pull` uses `scp`.
- **Read-only ZFS browsing** with a strict path guard; feature-detected.
- **Safe `.ssh` sync**: plan by default, atomic replace, pre-change backup.

## The remote shell is restricted

rsync.net does not interpret pipelines and does not expand `$VAR`, so `sshx.py`
issues only simple argv commands (`pwd`, `df`, `du`, `ls`, `cp`, `mv`, `rm`).
File transfer uses `scp`; remote atomic replacement uses `mv`.
