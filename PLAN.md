# PLAN — `zpaqr`: zpaq-based backup software for rsync.net

Scaffolded from `README.md`. This document is the implementation plan, not the
implementation. It records what the README asks for, what the environment
already provides, the chosen architecture, and an ordered task list with
acceptance criteria.

---

## 1. Product summary (from README.md)

A local-first backup application that:

1. Targets **rsync.net** by default, but is driven by a **config file** so it
   works with any non-interactive SSH server.
2. Does **incremental / differential** backup by default, with **layer
   timestamps** (browsable versions).
3. Ships a **simple web interface** with basic filesystem statistics.
4. Backs up **single files and directories**.
5. On **ZFS servers only**, exposes a separate browser for ZFS snapshots via the
   hidden `.zfs` directory (rsync.net style).
6. **Syncs the `.ssh` folder** so the server can be configured locally (add /
   remove SSH keys, edit `known_hosts`, etc.).

### Hard constraints

- English-only, UTF-8.
- **All-local except for the `.zpaq` archive file(s) and sync artifacts.** No
  server-side agent, runtime, or daemon is required on the remote. All
  compression, dedup, and indexing happens on the client.

### Reference resources (evaluated, not vendored)

| Resource | Role in this plan |
|---|---|
| **ZpaqFranz** (`fcorbelli/zpaqfranz`) | Core engine. Provides archiver, native SFTP transport, and ZFS helpers. |
| rizpaq (`AmbaRu/rizpaq`) | Prior art for a config/management UI. Reference only. |
| ZpaqTreeView (`EpicGazel/ZpaqTreeView`) | Prior art for single-file restore TUI. Reference only. |
| PyZpaq (`CPB9/pyzpaq`) | Optional Python bindings. Not required if we shell out to the CLI. |
| zpaqfuse (`dannyboy76705/zpaqfuse`) | Optional read-only mount. Stretch goal. |
| ~~zpaqgui~~, ~~PowerExplorer~~ | Out of scope (commented out in README). |

---

## 2. Environment recon (verified during planning)

### 2.1 Local machine

- macOS (Darwin arm64).
- Available toolchains: **Go 1.27**, Node 26, Rust 1.100, Python 3.15.
- `zpaqfranz` **not installed**; available via Homebrew (`brew install zpaqfranz`, v66.5).

### 2.2 rsync.net account (from `$HOME/.ssh/ssh_config`)

```
Host rsync.net
  Hostname rsync.example.net
  Port 22
  User user1234
  IdentityFile ~/.ssh/id_ed25519
  IdentitiesOnly yes
```

- SSH login works with the `rsync.net` alias.
- Remote home: `/home/user` (FreeBSD path).
- Remote OS: FreeBSD-family; **restricted shell** — shell pipelines (`|`) are
  not interpreted, `$VAR` is not expanded in the command string. Treat the
  remote as "argv-only": issue simple, single commands.
- Remote `PATH` provides: `rsync`, `rclone`, `borg*`, `git`, `git-lfs`, `tree`,
  `unison`, `s3cmd`/`s5cmd`, `sqlite3_rsync`, `svn*`, `xxhsum`.
- **no `zpaqfranz`** preinstalled.
- `python3` available through `uv` command (may have `rtk uv` wrapper inside `pi`)
- Existing data in home: `home-sync/` (Documents, Downloads, Music, Pictures,
  Tutorials, Videos), `hp-at-allisons/`, `rsync_verify_*.txt`.
- Remote `~/.ssh/` contains only `authorized_keys` (423 B).

### 2.3 ZFS snapshots (confirmed available)

```
/home/user/.zfs/snapshot/daily_2026-12-12
                                          ..._2026-12-18
```

Snapshots are exposed read-only via the hidden `.zfs` dir, exactly as the README
describes. The ZFS browser feature is therefore viable and should be
**feature-detected** at runtime (a non-ZFS host simply has no `.zfs`).

### 2.4 ZpaqFranz capabilities (confirmed from upstream source/help)

- Deduplicated, incremental, **multiversioned** archives in a single `.zpaq`
  file (`a` appends a new version; `i` lists versions; `x -until N` restores a
  version; `l` lists files).
- AES-256 encryption via `-key` (plus optional Franzen).
- **Native SFTP transport** with verbs:
  - `sftp upload <local> <remote>` — single-file upload
  - `sftp rsync <local-files> <remote-folder>` — rsync-like differential upload
    (`-force` disables append)
  - `sftp verify` / `sftp 1on1` — quick compare local vs remote
  - `sftp ls|size|quick|delete|mkdir` — remote management
  - Connection flags: `-host -user -password|-ssh <keyfile> -port -bandwidth`
- **ZFS helpers** (`zfslist`, `zfssize`, `zfspurge`, `zfsadd`, `zfsbackup`,
  `zfsrestore`, ...) — relevant only if we later want server-side ZFS work;
  browsing `.zfs/snapshot` needs only directory reads.
- Distributed for macOS (Homebrew) and FreeBSD (`pkg install zpaqfranz`; a
  release binary can also be dropped in `~/bin`).

**Design consequence:** the README constraint "all-local except the `.zpaq`
file" maps cleanly onto `zpaqfranz`'s own SFTP verbs. The application never
needs a remote agent for backup/restore — only plain reads for ZFS browsing and
`.ssh` sync.

### 2.5 Transport finding (verified during construction)

`zpaqfranz sftp ls …` fails on this machine with `Protocol "sftp" not
supported`. The cause is **not** the zpaqfranz build: SFTP *is* compiled in
(banner `SFTP-L4`), but zpaqfranz loads libcurl **dynamically at run time**
(`dlopen`, not linked — `otool -L` shows only `libSystem`/`libc++`). The libcurl
it resolves (Apple's, via the dyld shared cache) lacks the SFTP protocol.
**Rebuilding zpaqfranz would not fix this** — the deficit is the runtime
libcurl. See `docs/ZPAQFRANZ_OPTIONS.md` for the full analysis and options.

Verified fallback: local **`rsync` 3.5.2 over SSH works against rsync.net**
(`rsync -n -av -e 'ssh -i …' … rsync.net:backups/…` succeeds). rsync also
supports `--append`, matching zpaqfranz's own recommended low-bandwidth upload
strategy.

**Decision (chosen): Option C + D — build from source and vendor libcurl.**
Rather than depend on a system `zpaqfranz` and whatever `libcurl` the loader
finds, `zpaqr` builds its own binary and bundles a SFTP-capable libcurl:

- **C — build from source:** `build/build.py` compiles the pinned
  `zpaqfranz.cpp` (`-DSFTP -DNOJIT`) for each target.
- **D — vendor libcurl:** a **minimal libcurl is built from source** (SFTP via
  `libssh2`; TLS, libpsl, nghttp2, GSSAPI, zlib, brotli, zstd disabled) against
  conda-forge's `libssh2`, then the runtime closure (`libssh2`, `libcrypto`,
  `libz`) is vendored and verified. This avoids libpsl→ICU (~32 MiB).

Targets: **`aarch64-darwin`** (native clang) and **`x86_64-linux-gnu`**
(`zig c++`). Each produces `dist/<target>/{bin/zpaqfranz,lib/,manifest.json}`.
The runtime prepends the bundle's `lib/` to `DYLD_LIBRARY_PATH` /
`LD_LIBRARY_PATH`, so SFTP works with no system dependency. Details:
`docs/BUILD.md`.

`rsync` over SSH remains a **verified fallback** and a candidate
`Transport` backend for the transfer layer (Phase 3); native `sftp` verbs are
the primary path once the built runtime is in use.

---

## 3. Recommended stack

**Primary: Python 3 (uv-managed venv) + embedded web UI + `zpaqfranz`
subprocess.**

Rationale:

- **Python is more stable than shell for orchestration.** Shell scripts are
  fragile across environments (PATH, `set -e`/pipefail differences, zsh vs bash
  variable handling, quoting, locale). Python gives explicit control flow,
  typed errors, and deterministic argument passing.
- **uv** provides a reproducible, isolated interpreter and lockfile:
  `uv venv .venv` then `.venv/bin/python3` (via `source .venv/bin/activate`),
  pinned in `uv.lock`. On this machine `uv` may be wrapped by `rtk`
  (`rtk uv <args>`), so scripts must call `uv` through `PATH`, never a hardcoded
  absolute path.
- Matches the referenced prior art (`rizpaq`, `ZpaqTreeView`, `PyZpaq`), all
  Python, easing reuse of their archive-parsing and TUI ideas.
- Rich standard library for the parts we need: `subprocess` (no shell),
  `tomllib` (config), `http.server`/`sqlite3`, and `argparse` for the CLI.
- No remote runtime is implied: the README's "all-local" constraint holds
  because only the local venv runs Python; the remote only ever stores `.zpaq`
  files.

**Alternative** (documented, not chosen): Go for a single static binary. Kept in
mind only if a self-contained distribution ever becomes a hard requirement. The
`zpaqfranz` wrapper is defined behind an interface so the language choice stays
reversible.

**Frontend:** server-rendered HTML + htmx (or minimal vanilla JS), no build
step. Served from the Python process.

### 3.1 Subprocess-first policy (stability)

- All privileged logic lives in **Python modules that call external programs via
  `subprocess.run([...])` with an argument list** (never `shell=True`).
- **Shell scripts are bootstrap/ancillary only** — installing `zpaqfranz`,
  creating the venv, or developer convenience. They must **not** implement
  backup, restore, sync, retention, scheduling, or any core competency.
- Where a shell script and a Python module could both do a job, the Python
  module wins by default; a shell script is allowed only when it is the
  ecosystem-standard entry point (e.g. a launchd wrapper that immediately execs
  the venv Python).

---

## 4. Architecture

```
┌─────────────────────────── local machine ───────────────────────────┐
│  zpaqr  (Python, .venv)                                              │
│                                                                     │
│  web/  ── HTTP handlers ──►  zpaqr.backup   (orchestration)         │
│                                  │                                   │
│                                  ├─ zpaqr.zpaqfranz (subprocess)     │
│                                  │     • a  (incremental archive)    │
│                                  │     • i/l/x (versions, files)    │
│                                  │     • sftp upload|rsync|verify|ls │
│                                  │                                   │
│                                  ├─ zpaqr.sshx   (SSH/SFTP)         │
│                                  │     • .zfs/snapshot browsing     │
│                                  │     • .ssh sync (rsync/atomic)   │
│                                  │     • df / remote stats          │
│                                  │                                   │
│                                  └─ zpaqr.stats  (local + remote)   │
│                                                                     │
│  config: config.toml   secrets/: ssh key + ssh_config (gitignored)  │
│  staging/: local working .zpaq files (gitignored)                   │
└─────────────────────────────────────────────────────────────────────┘
                              │ SFTP (zpaqfranz) / SSH (reads)
                              ▼
┌──────────────────────── rsync.net (no agent) ───────────────────────┐
│  ~/backups/<job>/<name>.zpaq      (the only remote payload)          │
│  ~/.zfs/snapshot/daily_YYYY-MM-DD (read-only ZFS browse)             │
│  ~/.ssh/authorized_keys, known_hosts (sync target)                   │
└─────────────────────────────────────────────────────────────────────┘
```

### Core flows

1. **Backup run**
   `zpaqfranz a staging/<job>.zpaq <sources...> -key <pass> -m<method>`
   → `zpaqfranz sftp rsync staging/<job>.zpaq <remote>/backups/<job>/ -host … -ssh <key>`
   → `zpaqfranz sftp verify …` → record run in local state DB.
   Only changed bytes travel; each run appends a version (layer timestamp).

2. **Restore**
   List versions (`i`) and files (`l`) → extract to a target dir
   (`x <archive> -to <dir> -until <version>`) locally, or fetch the archive from
   remote first (`sftp upload/download`). Optional single-file browse.

3. **ZFS browse** (feature-detected)
   SSH `ls <home>/.zfs/snapshot` → list `daily_*`; browse a snapshot by listing
   subpaths; download selected files via SFTP. Read-only, never writes under
   `.zfs`.

4. **`.ssh` sync**
   Diff local `~/.ssh` (or a project-managed dir) against remote `~/.ssh`.
   Push/pull with atomic replace and a pre-change backup of `authorized_keys`.
   Never silently drop keys; surface conflicts in the UI.

5. **Stats**
   Local: disk usage of sources/staging. Remote: `df`/quota + archive sizes via
   `sftp size`/`ls`.

---

## 5. Proposed repository layout

```
zpaqr/
├── README.md
├── PLAN.md
├── .gitignore
├── pyproject.toml                 # project metadata + deps (uv)
├── uv.lock                        # committed lockfile
├── .python-version                # pinned interpreter for uv
├── Makefile                       # build targets: aarch64-darwin, x86_64-linux-gnu
├── build/build.py                 # build driver: compile zpaqfranz + vendor libcurl
├── dist/                          # GITIGNORED — built binaries + vendored libs
├── third_party/cache/             # GITIGNORED — pinned zpaqfranz.cpp cache
├── src/zpaqr/                     # all core logic — Python, no shell
│   ├── __init__.py
│   ├── __main__.py                # `python -m zpaqr`
│   ├── cli.py                     # argparse: serve, run, list, restore, sync, verify
│   ├── config.py                  # load + validate TOML, defaults, path expansion
│   ├── errors.py                  # typed exceptions
│   ├── zpaqfranz.py               # binary discovery, arg builder, output parser
│   ├── sshx.py                    # SSH/SFTP client, .zfs browse, .ssh sync
│   ├── backup.py                  # job orchestration, verify, retention
│   ├── restore.py                 # version/file listing + extraction
│   ├── stats.py                   # local + remote filesystem statistics
│   ├── state.py                   # local run history (SQLite)
│   └── web/                       # HTTP handlers, templates, static assets
├── config/config.example.toml
├── secrets/rsync.net/             # GITIGNORED — copied credentials
│   ├── id_ed25519  (0600)
│   ├── id_ed25519.pub
│   └── ssh_config
├── staging/                       # GITIGNORED — local .zpaq working files
├── scripts/                       # BOOTSTRAP ONLY — no core logic
│   ├── install-zpaqfranz.sh       # brew on macOS, release binary on Linux/BSD
│   └── bootstrap.sh               # uv venv + sync, then delegates to Python
├── packaging/
│   └── launchd/com.avery.zpaqr.plist   # thin wrapper -> .venv/bin/python -m zpaqr
├── docs/
│   ├── ARCHITECTURE.md
│   ├── BUILD.md                   # build targets and the C+D rationale
│   ├── ZPAQFRANZ_OPTIONS.md       # exit-code + SFTP analysis
│   ├── CONFIG.md
│   └── OPERATIONS.md
└── tests/
    ├── fixtures/
    └── test_*.py
```

---

## 6. Configuration sketch

`config/config.example.toml`:

```toml
[app]
listen = "127.0.0.1:13050"          # bind localhost only by default
data_dir = "./staging"
state_db = "./run/zpaqr.db"
zpaqfranz_path = "zpaqfranz"       # resolved via PATH or absolute

[[servers]]
name = "rsync.net"
host = "rsync.example.net"
port = 22
user = "user1234"
identity_file = "./secrets/rsync.net/id_ed25519"
known_hosts = "~/.ssh/known_hosts"
remote_root = "/home/user/backups"
zfs = true                          # feature-detected at connect; this is a hint

[[jobs]]
name = "home-docs"
server = "rsync.net"
sources = ["~/Documents", "~/Projects"]
exclude = ["**/node_modules/**", "**/.git/**"]
method = "m5"                       # zpaqfranz compression method
encrypt = true
key_ref = "env:ZPAQR_PASSPHRASE"    # never store the passphrase in plaintext
retention = "30d 12w 12m"           # layer pruning policy (design TBD)
schedule = "daily 03:30"
```

Passphrase resolution order: OS keychain → env var → interactive prompt.
**Never** written to config or logs.

---

## 7. Phased task list

### Phase 0 — Scaffold & guardrails *(done)*
- [x] Create `.gitignore` covering secrets, archives, staging, build output.
- [x] Copy rsync.net credentials to `secrets/rsync.net/` (0600) and reference
      them in `.gitignore`.
- [x] Confirm `zpaqfranz` v66.5f installed via Homebrew; `uv` 0.13 available
      (may be wrapped as `rtk uv`).
- [x] `pyproject.toml` + `.python-version` (3.13); `uv venv .venv` + `uv sync`.
- [x] `src/zpaqr/` package skeleton with typed module boundaries
      (`errors`, `proc`, `zpaqfranz`, `config`, `cli`).
- [x] `scripts/install-zpaqfranz.sh` + `scripts/bootstrap.sh` (bootstrap only).
- **Done:** `python -m zpaqr --help` / `doctor` / `config validate` all work;
  no secret path is tracked by git.

### Phase 1 — zpaqfranz wrapper & core engine *(done)*
- [x] `src/zpaqr/zpaqfranz.py`: locate binary, build args safely
      (`subprocess.run([...])`, never `shell=True`), parse stdout, map failures
      to typed errors (`CommandError` / `ArchiveError`).
- [x] Wrap archiver verbs: `add`, `versions (i)`, `list_files (l)`,
      `extract (x)`, `test (t)`.
- [x] Wrap SFTP verbs: `upload|rsync|verify|ls|size|mkdir|delete` (present;
      raise `SftpUnsupportedError` on builds without SFTP).
- [x] Output-parser tests against captured fixtures + real-binary integration
      tests (`tests/`), 14 passing; ruff clean.
- **Done:** create → append → list versions → extract a specific version works
  end-to-end locally (verified against zpaqfranz v66.5f).
- **Note (corrected):** exit codes are conventional and reliable — `0` success,
  `1` warnings, `2` errors. The one gap is that an **unknown option is silently
  ignored** (`00562! Unknown option ignored`, `rc=0`), so the wrapper validates
  inputs and still scans output for classification. See
  `docs/ZPAQFRANZ_OPTIONS.md`.

### Phase 1.5 — Self-contained runtime: build zpaqfranz + vendor libcurl *(done)*
- [x] `build/build.py`: pin source (`66.5`, sha256), compile for each target,
      vendor a SFTP-capable libcurl and its dependency closure.
- [x] Targets **`aarch64-darwin`** (Apple clang) and **`x86_64-linux-gnu`**
      (`zig c++`); root `Makefile` exposes both.
- [x] Closure resolution (`otool -L` on macOS; pure-Python ELF `DT_NEEDED` on
      Linux) with a completeness check that fails the build on a missing dep.
- [x] Runtime env injection (`zpaqr.zpaqfranz.library_env`) and bundle
      auto-detection (`zpaqr.platform`); CLI `--lib-dir`.
- [x] `python -m zpaqr doctor` reports binary, libcurl dir, and SFTP availability.
- [x] `docs/BUILD.md`.
- [x] Slim the bundle: build libcurl from source, minimal features → **~7 MiB**
      (was ~46 MiB); only `libcrypto` (~5 MiB) remains, the crypto libssh2 needs.
- **Verified:** the `aarch64-darwin` bundle runs and performs SFTP against
  rsync.net with no system libcurl and only 5 vendored libraries. The
  `x86_64-linux-gnu` target is defined for native builds on the Linux hosts
  where the program will be installed; it is **not built or run here**.
- **Follow-ups:** build `libssh2` against mbedTLS to shrink `libcrypto`; add a
  Linux CI job to build and smoke-test the Linux target.

### Phase 2 — Backup & restore orchestration *(done)*
- [x] `src/zpaqr/transport.py`: `Transport` protocol with `LocalTransport`,
      `SftpTransport` (native zpaqfranz verbs; `pull` via `scp` — there is no
      SFTP download verb) and `RsyncTransport` (fallback).
- [x] `src/zpaqr/backup.py`: run a job (archive → push → verify), layer
      timestamps, and record each run in the state DB.
- [x] `src/zpaqr/restore.py`: enumerate versions/files; extract a version or a
      single path to a chosen dir (pulls the archive if not local).
- [x] `src/zpaqr/state.py`: SQLite run history.
- [x] CLI: `backup`, `restore`, `versions`, `files`, `verify`, `cleanup`.
- [x] Integrity: `sftp verify` after every upload; the run fails on mismatch.
- **Done:** a real run against rsync.net uploaded only appended bytes
  (2,535→5,039 B archive, 2,504 B transferred) and verified; a restore
  reproduced the source tree. Live test artifacts left at
  `/home/user/backups/zpaqr-test/` (removable via
  `zpaqr cleanup zpaqr-test --yes`).

### Phase 3 — Remote stats & `.ssh` sync *(done)*
- [x] Transports (`LocalTransport`, `SftpTransport`, `RsyncTransport`).
- [x] `src/zpaqr/sshx.py`: argv-only remote commands over the restricted shell
      (`BatchMode`, `ConnectTimeout`), `df`/`du` parsing, `ls -la` parsing.
- [x] `src/zpaqr/stats.py`: local disk/staging stats and remote `df` + scoped
      `du` of the backups dir + archive sizes.
- [x] `.ssh` sync: diff local vs remote (`plan_ssh_sync`), atomic push/pull
      (temp file + `mv`/`os.replace`), pre-change backup of the target file,
      conflict reporting. Plan-only by default; applying requires
      `--push`/`--pull` **and** `--yes`.
- **Verified live:** `zpaqr stats zpaqr-test` reports local disk, remote `df`
  (1.0T avail, 3% used), target size, and archive sizes; `zpaqr ssh-sync
  rsync.net` produced a correct plan (30 to push, `authorized_keys` flagged as a
  size conflict) without changing anything.
- **Follow-ups:** surface `quota` when a server reports it. (Scoping: done —
  the `[ssh]` config limits the sync to server-relevant files by default.)

### Phase 4 — Web UI *(done, CSRF pending)*
- [x] `src/zpaqr/web/`: stdlib `ThreadingHTTPServer` (no third-party framework,
      no build step). Dashboard (jobs + status + recent runs), job page
      (versions + files), stats page, `.ssh` plan page.
- [x] `JobRunner` runs backups on a worker thread; the dashboard auto-refreshes
      (meta refresh) and `/api/status` exposes JSON status.
- [x] Restore form (synchronous) and a `zpaqr serve` command.
- [x] Binds `127.0.0.1` by default; responses contain no secrets.
- [x] Tests: routing/rendering against an in-process server.
- **Verified:** `zpaqr serve` renders the dashboard and `/stats?job=…` against
  rsync.net.
- **Follow-ups:** a richer restore browser and htmx for partial updates
  instead of full-page refresh. (CSRF: done — per-process token on POST.)

### Phase 5 — ZFS snapshot browser (ZFS-only) *(done, download pending)*
- [x] `src/zpaqr/zfs.py`: feature-detect `.zfs/snapshot`, list snapshots, browse
      read-only, strict path-traversal guard (normalized paths must stay under
      the snapshot root).
- [x] CLI `zpaqr zfs <server> [--snapshot S] [--path P]`.
- [x] Web `/zfs?server=&snapshot=&path=` page; the dashboard shows a `zfs` link
      only for servers marked `zfs = true`, and non-ZFS hosts render a notice.
- **Verified live:** listed the 7 `daily_2026-12-*` snapshots on user1234 and
  browsed the snapshot root and `home-sync/` inside a snapshot.
- **Follow-ups:** human-friendly snapshot labels. (Selective download: done —
  `zpaqr zfs <server> --snapshot S --path P --download LOCAL`.)

### Phase 6 — Scheduling, retention, packaging, docs *(done)*
- [x] `src/zpaqr/schedule.py`: parse `daily HH:MM` / `weekly D HH:MM` / `hourly`
      / `every Nh|Nm`; `is_due` against the last recorded run.
- [x] `zpaqr run-due` (the scheduled entry point) and `zpaqr prune`
      (retention via `zpaqfranz repack`, with `--dry-run`).
- [x] `src/zpaqr/packaging.py` + `zpaqr schedule --format launchd|systemd`;
      example units under `packaging/`.
- [x] `docs/ARCHITECTURE.md`, `docs/CONFIG.md`, `docs/OPERATIONS.md`.
- **Verified live:** `prune --dry-run` pulled the rsync.net archive and previewed
  retention (`7d4w12my` → keep 1 of 1); `run-due --dry-run` reported the job
  due; `schedule --format launchd` produced a plist with absolute paths.
- **Stretch (not done):** read-only mount (zpaqfuse / `zpaqfranz mount`), PyZpaq.

---

## 8. Risks & mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Restricted remote shell (no pipes/`$VAR`) | Command construction fails | Never rely on remote shell; use zpaqfranz SFTP + simple argv reads only. |
| Remote has no `python3`/`zpaqfranz` | Can't run helpers server-side | Keep all logic local; SFTP for transport; document optional `~/bin` binary. |
| Private key copied into repo tree | Credential leak | `secrets/` is gitignored and 0600; add a pre-commit secret scan; consider keychain-only. |
| Passphrase handling | Leak via config/logs | Keychain/env/prompt only; redact logs; never persist. |
| `.zfs` absent on non-ZFS hosts | UI shows dead feature | Runtime feature detection; hide when absent. |
| `authorized_keys` sync clobbers access | Lockout | Atomic write + mandatory pre-change backup + dry-run diff. |
| Version-pruning semantics in zpaqfranz | Data loss | Dry-run, explicit confirmation, keep last N always. |
| `zpaqfranz` API/output drift across versions | Parser breakage | Pin a minimum version; golden tests; typed error mapping. |

---

## 9. Open questions (decide before Phase 2)

1. **Restore scope:** extract always locally, or also support "restore directly
   back to remote"? (README implies local.)
2. **Encryption default:** require `-key` for every archive, or per-job opt-in?
3. **Retention syntax:** adopt zpaqfranz's native scheme (`7d4w12my`) or a custom
   one?
4. **`.ssh` sync direction:** bidirectional, or explicitly push/pull per action?
5. **Multi-job concurrency:** serialize runs (safer for a single `.zpaq`) or
   allow parallel jobs with separate archives?
6. **Distribution:** Homebrew tap, release binary, or source only?

---

## 9a. Status

Phases 0–6 are implemented and live-verified against rsync.net as of **v0.1.0**
(the initial complete working prototype). Remaining follow-ups are tracked
inline in each phase and summarised here:

- [x] web CSRF protection (per-process token required on every POST)
- [x] shrink `libcrypto` via mbedTLS — **investigated, not viable**: libssh2's
      mbedTLS/libgcrypt backends lack ed25519 (only OpenSSL has it); a minimal
      OpenSSL build saves <0.5 MiB. Documented in `docs/BUILD.md`.
- [x] `.ssh` include/exclude scoping (`[ssh]` config; private keys opt-in)
- [x] selective ZFS snapshot download (`zpaqr zfs … --download`)
- [x] automated removal: `ephemeral` job flag (plus the `cleanup` command)

## 10. Definition of done (whole project)

- A single local binary starts a web UI on localhost.
- A configured job performs incremental, encrypted, versioned backups to
  rsync.net using only the `.zpaq` file remotely.
- Any version or single file can be listed and restored.
- ZFS snapshots are browsable when present.
- `~/.ssh` can be synced safely.
- No secret is ever committed; `.gitignore` and `secrets/` enforce this.
- Docs allow a new operator to install, configure, back up, and restore.
