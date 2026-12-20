# zpaqr

zpaq-based backup software for [rsync.net](https://rsync.net) — and any other
non-interactive SSH server. Incremental, encrypted, versioned backups, a small
web UI, ZFS snapshot browsing, and a safe `.ssh` sync. Everything runs locally;
the only thing that lives on the server is the `.zpaq` archive.

## Getting started

```sh
git clone https://github.com/averyfreeman/zpaqr && cd zpaqr
./scripts/bootstrap.sh                 # uv venv + uv sync
cp config/config.example.toml config/config.toml   # then edit
.venv/bin/python -m zpaqr doctor       # checks zpaqfranz, libcurl, SFTP
```

Build the self-contained runtime (zpaqfranz + a minimal SFTP libcurl) — optional
but recommended; without it, `zpaqfranz` is taken from `PATH`:

```sh
make                 # builds for the host platform into dist/
```

Configure a server and a job in `config/config.toml`, then:

```sh
export ZPAQR_PASSPHRASE=…                       # if the job is encrypted
.venv/bin/python -m zpaqr backup home-docs      # run a backup (incremental)
.venv/bin/python -m zpaqr versions home-docs    # list layers
.venv/bin/python -m zpaqr restore home-docs ./restore --until 3
.venv/bin/python -m zpaqr serve                 # web UI on 127.0.0.1:8787
```

Other commands: `files`, `verify`, `prune` (retention), `run-due` (scheduling),
`stats`, `zfs` (ZFS snapshot browsing), `ssh-sync`, `cleanup`, `schedule`.

### Documentation

- [`docs/OPERATIONS.md`](docs/OPERATIONS.md) — day-to-day tasks and troubleshooting
- [`docs/CONFIG.md`](docs/CONFIG.md) — every config key
- [`docs/BUILD.md`](docs/BUILD.md) — build targets and the vendored runtime
- [`docs/PACKAGING.md`](docs/PACKAGING.md) — installers (`.pkg`, `.deb`, `.rpm`, `.tar.zst`)
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — modules and data flow
- [`PLAN.md`](PLAN.md) — the project plan and phase status

---

### Design:
 - Intended for `rsync.net`, but config file for using with other non-interactive SSH servers
 - Incremental / differential backup by default, with layer timestamps
 - Simple web-based interface with basic filesystem statistics
 - Single file and directory
 - (ZFS only) separate menu for browsing zfs snapshots via hidden `.zfs` dir (like on `rsync.net`)
 - Syncs `.ssh` folder for easy local configuration of server, adding / removing SSH keys, editing `known_hosts`, etc.

### Constraints:
 - English-only, UTF-8 character set
 - All-local except for `.zpaq` archive file(s) and any sync artifacts

### Resources:
 - ZpaqFranz [ Perhaps most updated fork of Zpaq ]: `https://github.com/fcorbelli/zpaqfranz.git`
 - rizpaq [ python-based config / management UI ]: `https://github.com/AmbaRu/rizpaq`
 - ZpaqTreeView [ Python-based single-file restoration TUI ]: `https://github.com/EpicGazel/ZpaqTreeView.git`
 - PyZpaq [ python bindings ]: `https://github.com/CPB9/pyzpaq.git`
 - zpaqfuse [ read-only FUSE mounter ]: `https://github.com/dannyboy76705/zpaqfuse.git`
<!-- zpaqgui [ ancient Java GUI ]: `https://github.com/thometal/zpaqgui.git` -->
<!-- PowerExplorer [ swiss-army-knife file opener for Android ]: `https://github.com/PowerExplorer/PowerFileExplorer.git` -->
