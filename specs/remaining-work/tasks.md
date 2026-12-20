# zpaqr — remaining work (executable plan)

> **For agentic workers:** run with `task-runner:run-tasks`
> (`python3 <plugin-root>/scripts/task_queue.py`). One task per turn.
> Each task references the GitHub issue it closes.

**Goal:** close the `ready-for-agent` issues (#1, #2, #3, #5, #6, #7) and
forward-fix the tracked-file half of #4.

## Global Constraints

- Python 3.11+; no new runtime dependencies.
- Shell-free subprocess calls; external programs via argv lists.
- Every task ends with `ruff check .` clean and `pytest` green.
- Commit per task with `closes #N` in the message.

## Review Focus

- `exclude` must not silently drop everything (verify a kept file survives).
- Web CSRF must still be enforced after the partial-update change.
- Sanitization must not break the live test's skip logic.

---

### Task 1: Apply `exclude` patterns when building an archive (closes #1)

**Blocked by:** None (can start immediately)

**Files:**
- Modify: `src/zpaqr/zpaqfranz.py` (`add`)
- Modify: `src/zpaqr/backup.py` (`run_backup`)
- Modify: `docs/CONFIG.md`
- Test: `tests/test_backup_local.py`

**What it delivers:** `zpaqr backup` honors a job's `exclude` globs by passing
`-not <pattern>` per entry to zpaqfranz.

- [ ] Step 1: Add `exclude` to `Zpaqfranz.add` (one `-not` per pattern).
- [ ] Step 2: Pass `job.exclude` from `run_backup`.
- [ ] Step 3: Integration test — `exclude = ["*.tmp"]` omits the `.tmp` file, keeps the rest.
- [ ] Step 4: `docs/CONFIG.md`: drop "reserved; not yet applied".
- [ ] Step 5: `ruff` + `pytest`; commit.

---

### Task 2: README quickstart (closes #2)

**Blocked by:** None (can start immediately)

**Files:**
- Modify: `README.md`

**What it delivers:** a Getting-started section taking a new operator from clone
to first restore, linking the docs.

- [ ] Step 1: Add Getting started (bootstrap, `doctor`, config, `backup`, `restore`).
- [ ] Step 2: Link `docs/OPERATIONS.md`, `docs/CONFIG.md`, `docs/BUILD.md`, `docs/ARCHITECTURE.md`.
- [ ] Step 3: Keep the original design section.
- [ ] Step 4: `ruff` + `pytest`; commit.

---

### Task 3: Surface remote `quota` when a server reports it (closes #6)

**Blocked by:** None (can start immediately)

**Files:**
- Modify: `src/zpaqr/sshx.py`, `src/zpaqr/stats.py`, `src/zpaqr/cli.py`
- Test: `tests/test_sshx.py`

**What it delivers:** `zpaqr stats` shows quota when the server returns output;
blank output is not an error.

- [ ] Step 1: `parse_quota` + `remote_quota` in `sshx.py`.
- [ ] Step 2: Include quota in `RemoteStats`; print it in `_cmd_stats`.
- [ ] Step 3: Unit test the parser; blank -> None.
- [ ] Step 4: `ruff` + `pytest`; commit.

---

### Task 4: Human-friendly ZFS snapshot labels (closes #7)

**Blocked by:** None (can start immediately)

**Files:**
- Modify: `src/zpaqr/zfs.py`, `src/zpaqr/cli.py`, `src/zpaqr/web/templates.py`
- Test: `tests/test_zfs.py`

**What it delivers:** `daily_2026-12-18` -> `2026-12-18 (daily)`; snapshots
newest-first.

- [ ] Step 1: `label_snapshot(name)` + newest-first sort.
- [ ] Step 2: Use it in the CLI listing and the web page.
- [ ] Step 3: Unit tests for the parser and fallback.
- [ ] Step 4: `ruff` + `pytest`; commit.

---

### Task 5: Web restore browser and partial updates (closes #5)

**Blocked by:** None (can start immediately)

**Files:**
- Modify: `src/zpaqr/web/app.py`, `src/zpaqr/web/templates.py`, `src/zpaqr/web/static/`
- Test: `tests/test_web.py`

**What it delivers:** browse a version's files and restore a selected path from
the UI; the run status updates without a full-page reload.

- [ ] Step 1: `/job` shows files per version with a restore form (CSRF-protected).
- [ ] Step 2: Add a small `fetch`-based poll for `/api/status` instead of meta refresh.
- [ ] Step 3: Tests: job page renders a restore form; POST /restore needs CSRF.
- [ ] Step 4: `ruff` + `pytest`; commit.

---

### Task 6: CI workflow — build + test on Linux and macOS (closes #3)

**Blocked by:** None (can start immediately)

**Files:**
- Create: `.github/workflows/ci.yml`

**What it delivers:** CI builds the runtime and runs the suite on both platforms.

- [ ] Step 1: Linux job: `uv sync`, `make host`, `pytest`.
- [ ] Step 2: macOS job: `uv sync`, `make host`, `pytest`.
- [ ] Step 3: Cache `uv` and `third_party/cache/`; no secrets.
- [ ] Step 4: Validate YAML; commit.

---

### Task 7: Sanitize account identifiers in tracked files (part of #4)

**Blocked by:** None (can start immediately)

**Files:**
- Modify: `PLAN.md`, `config/config.example.toml`, `docs/CONFIG.md`
- Modify: `tests/test_config.py`, `tests/test_sftp_live.py`, `tests/test_sshx.py`, `tests/test_transport.py`, `tests/test_zfs.py`

**What it delivers:** the maintainer's rsync.net account id/host/path are replaced
with neutral placeholders. (History rewrite is a separate destructive step and is
**not** done here.)

- [ ] Step 1: Replace id/host/home path with `user1234` / `rsync.example.net` / `/home/user`.
- [ ] Step 2: `git grep` confirms no occurrence remains in tracked files.
- [ ] Step 3: `ruff` + `pytest`; commit.
