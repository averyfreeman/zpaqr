# Operations

Day-to-day use of `zpaqr`.

## Install

```sh
git clone <repo> zpaqr && cd zpaqr
./scripts/bootstrap.sh          # uv venv + uv sync
cp config/config.example.toml config/config.toml   # then edit
.venv/bin/python -m zpaqr doctor
```

Or install a package (`.pkg`, `.deb`, `.rpm`, `.tar.zst`) — see
`docs/PACKAGING.md` — then just run `zpaqr doctor`.

`doctor` reports the zpaqfranz binary, the vendored libcurl dir, and whether
SFTP is available.

## Build the runtime (optional)

The runtime is built from pinned sources and vendored into `dist/`. The CLI
auto-detects it; without it, `zpaqfranz` is taken from `PATH`.

```sh
make                 # host platform (macOS arm64 or Linux x86-64)
make list            # targets
make clean           # remove dist/
```

See `docs/BUILD.md`. On Linux hosts, `make host` builds natively. `make
packages` builds installers into `dist/packages/` (`docs/PACKAGING.md`).

## Back up

```sh
export ZPAQR_PASSPHRASE=…            # if the job is encrypted
.venv/bin/python -m zpaqr backup home-docs            # run now
.venv/bin/python -m zpaqr backup home-docs --dry-run  # show the plan
.venv/bin/python -m zpaqr versions home-docs          # list layers
.venv/bin/python -m zpaqr files home-docs             # files in the latest layer
.venv/bin/python -m zpaqr verify home-docs            # integrity + remote size
```

Each run appends one version (a "layer timestamp"). Only the appended bytes are
uploaded. A job marked `ephemeral = true` deletes its remote archive right after
the run (handy for throwaway/test jobs).

## Restore

```sh
.venv/bin/python -m zpaqr restore home-docs ./restore --until 3
.venv/bin/python -m zpaqr restore home-docs ./restore --path Documents/a.txt
```

The archive is pulled from the server if it is not already in `data_dir`.

## Retention

```sh
.venv/bin/python -m zpaqr prune home-docs --dry-run   # preview
.venv/bin/python -m zpaqr prune home-docs             # apply, then re-upload
```

The `retention` spec uses zpaqfranz's format: `7d4w12my` keeps the last version
of each of the newest 7 days, 4 weeks, 12 months, and every year (plus a reserve
of the last 10). Pruning rewrites the archive and re-uploads it.

## Scheduling

`run-due` runs every job whose schedule has come around:

```sh
.venv/bin/python -m zpaqr run-due --dry-run
.venv/bin/python -m zpaqr run-due
```

Generate a periodic timer:

```sh
# macOS
.venv/bin/python -m zpaqr schedule --format launchd > ~/Library/LaunchAgents/com.avery.zpaqr.plist
launchctl load ~/Library/LaunchAgents/com.avery.zpaqr.plist

# Linux
.venv/bin/python -m zpaqr schedule --format systemd > /tmp/zpaqr.service
# split the output: [Unit]/[Service] -> zpaqr.service, [Unit]/[Timer] -> zpaqr.timer
sudo cp zpaqr.service zpaqr.timer /etc/systemd/system/
sudo systemctl enable --now zpaqr.timer
```

## Web UI

```sh
.venv/bin/python -m zpaqr serve            # http://127.0.0.1:8787
```

Dashboard (jobs + status + recent runs), job page (versions/files), stats, ZFS
browser, and `.ssh` plan. Backups run on a worker thread; the page refreshes
while one is in flight. Binds localhost only.

## `.ssh` sync

```sh
.venv/bin/python -m zpaqr ssh-sync rsync.net                 # plan (read-only)
.venv/bin/python -m zpaqr ssh-sync rsync.net --push --yes    # local -> remote
.venv/bin/python -m zpaqr ssh-sync rsync.net --pull --yes    # remote -> local
```

Changes are atomic (temp file then `mv`/`os.replace`) and the target file is
backed up on the server first. Applying requires a direction **and** `--yes`.

## ZFS snapshots (ZFS servers)

```sh
.venv/bin/python -m zpaqr zfs rsync.net
.venv/bin/python -m zpaqr zfs rsync.net --snapshot daily_2026-12-18
.venv/bin/python -m zpaqr zfs rsync.net --snapshot daily_2026-12-18 --path home-sync
.venv/bin/python -m zpaqr zfs rsync.net --snapshot daily_2026-12-18 \
    --path home-sync/Documents/a.txt --download ./a.txt
```

Read-only; paths are confined to the snapshot root.

## Remove a remote archive

```sh
.venv/bin/python -m zpaqr cleanup home-docs --yes
```

## Troubleshooting

| Symptom | Likely cause / fix |
|---|---|
| `sftp: unavailable` from `doctor` | vendored libcurl missing; run `make`, or set `app.lib_dir`. |
| `password incorrect` | wrong `key_ref` value. |
| backup hangs | a source path is large/unreachable; check `--dry-run`. |
| `no ZFS snapshots` | the account/host is not ZFS-backed, or `.zfs` is hidden. |
| `.ssh` push refused | pass both a direction and `--yes`. |
