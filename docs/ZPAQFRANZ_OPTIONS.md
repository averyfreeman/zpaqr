# zpaqfranz reliability & SFTP — analysis and options

Status: **decision pending** (recorded during the `v0.0.1` milestone).
Scope: the two findings from Phase 0/1 construction. Both concern the
`zpaqfranz` runtime, not our Python code.

---

## Finding 1 — exit codes

### What is actually true (corrected)

An earlier note claimed exit codes were "unreliable" because a wrong key seemed
to return `0`. That was a **measurement artifact**: the command was piped to
`tail`, and `$?` reported `tail`'s status. Re-tested without a pipe:

| Situation | rc |
|---|---|
| success | `0` |
| warnings (empty/nonexistent source) | `1` |
| errors (wrong key, corrupt archive, missing archive) | `2` |
| **unknown option silently ignored** (`-mZZZ`) | `0` ⚠ |

So the scheme is conventional and **reliable for genuine failures** (0/1/2).
The one real gap: an unrecognized option (e.g. a mistyped compression method)
is reported as `00562! Unknown option ignored` and the run **succeeds** with
`rc=0`. The wrapper already scans output for error markers, which catches this
class, but relying on text alone is fragile.

### Options

**Option 1 — Validate in Python + keep marker scan (recommended).**
Reject invalid input *before* invoking zpaqfranz (method must match a known set;
unknown flags rejected). Keep the output scan for error *classification* and as
a backstop. No shim, no rebuild, no upstream coordination. Cost: a small,
testable validation table.

**Option 2 — Exit-code translation shim.**
A tiny `zpaqr-zpaqfranz` wrapper that execs the real binary, parses output, and
returns canonical codes (`0` ok / `1` warning / `2` error). Value is limited:
our Python layer already does this, so the shim only helps *other* tools that
call `zpaqfranz` directly. It also adds a moving part and a second parse path.
Cost: low, but redundant.

**Option 3 — Patch upstream / build a fork.**
Modify `zpaqfranz.cpp` to hard-fail on unknown options. High cost (13 MB single
file), permanent divergence from upstream, and coordination with a solo
maintainer across a language barrier. Not recommended; Option 1 covers the risk
without forking.

**Recommendation:** Option 1.

---

## Finding 2 — SFTP support

### What is actually true

- The **Homebrew zpaqfranz binary already has SFTP compiled in** (banner
  `SFTP-L4`; `sftp ls` reaches libcurl and fails with
  `Protocol "sftp" not supported`, which is a *libcurl* error).
- zpaqfranz loads libcurl **dynamically at run time** — it is **not** linked
  into the binary (`otool -L` shows only `libSystem` and `libc++`). It tries
  `dlopen("libcurl.dylib")`, then a macOS helper `findso_macos("libcurl")` that
  scans `/opt/homebrew/Cellar/curl` recursively, then `/usr/local/lib`,
  `/usr/lib`.
- On this machine there is **no** `/usr/lib/libcurl.dylib` on disk and **no**
  `/opt/homebrew/Cellar/curl`. `dlopen("libcurl.dylib")` therefore resolves
  Apple's libcurl from the dyld shared cache, which **lacks the SFTP protocol**.
- Homebrew's `curl` formula **depends on `libssh2` and passes `--with-libssh2`**
  (its own test asserts the `SFTP` protocol), so installing it provides a
  SFTP-capable `libcurl.dylib`.

### The key consequence

**Rebuilding zpaqfranz does not, by itself, add SFTP.** The binary always loads
libcurl at run time, so SFTP depends on *which libcurl is found*, not on how
zpaqfranz was compiled. The deficit is the **runtime libcurl**, not the
zpaqfranz binary.

### Options

**Option A — rsync transport, no build (already the plan default).**
`rsync --append` over SSH is verified working against rsync.net and sends only
the new bytes of the growing `.zpaq`. Zero new dependencies. Does not use
zpaqfranz's native SFTP verbs.

**Option B — install a SFTP-capable libcurl, keep the packaged binary (low
effort).**
`brew install curl`, then invoke zpaqfranz with
`DYLD_LIBRARY_PATH=/opt/homebrew/opt/curl/lib` so `dlopen("libcurl.dylib")`
prefers the Homebrew libcurl (which has SFTP) over Apple's cached one. Our
Python wrapper already owns the subprocess environment, so this is a small,
centralized change. Keeps native SFTP verbs (`sftp rsync`, `sftp verify`,
`sftp ls`, …) and their chunk-level behaviour.

**Option C — build zpaqfranz from source (self-contained directive).**
Single 13 MB `zpaqfranz.cpp`, Apple clang 21 available; build with `-DSFTP`.
Gives us version pinning and the option to patch behaviour (e.g. strict exit
codes), but **still needs a SFTP-capable libcurl at run time** — so it must be
combined with Option B or D. Worth it only if we want to own the binary and
carry patches. Cost: build tooling, update cadence, upstream divergence.

**Option D — vendor a SFTP-capable libcurl (most self-contained, no zpaqfranz
build).**
Keep the Homebrew zpaqfranz and ship/point at a known libcurl (Homebrew keg or
a bundled dylib) via config. Combines B's result with an explicit, pinned
dependency. Avoids compiling 13 MB of C++.

**Recommendation:** ship **A as the default** (it already works and needs
nothing), and add **B** behind a config flag for users who want native SFTP
verbs. Revisit **D** if the project needs to be truly self-contained on hosts
without Homebrew. Treat **C** as a contingency, not a first step.

---

## Summary

| Finding | Recommended | Why |
|---|---|---|
| 1 — exit codes | Option 1: validate in Python, keep marker scan | codes are reliable; only unknown options slip through |
| 2 — SFTP | Option A default + Option B opt-in | SFTP is a *libcurl* problem, not a zpaqfranz-build problem |

Next action: implement Option 1 validation in `zpaqr.zpaqfranz` and add a
`transport` config switch (A/B) in Phase 2/3.
