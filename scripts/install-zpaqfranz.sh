#!/usr/bin/env bash
# Bootstrap helper: install the zpaqfranz runtime.  Ancillary only — zpaqr's
# core logic lives in Python (see PLAN.md §3.1).  This script does not run
# backups, restores, syncs, or any other core competency.
set -euo pipefail

MIN_VERSION="66.5"

have() { command -v "$1" >/dev/null 2>&1; }

if have zpaqfranz; then
  echo "zpaqfranz already installed: $(zpaqfranz --version | head -n1)"
  exit 0
fi

case "$(uname -s)" in
  Darwin)
    if have brew; then
      brew install zpaqfranz
    else
      echo "Homebrew not found; install it or download zpaqfranz manually." >&2
      exit 1
    fi
    ;;
  FreeBSD)
    if have pkg; then
      sudo pkg install -y zpaqfranz
    else
      echo "pkg not found; download a zpaqfranz release binary manually." >&2
      exit 1
    fi
    ;;
  *)
    echo "Unsupported platform $(uname -s); download a release binary from" >&2
    echo "https://sourceforge.net/projects/zpaqfranz/files/ and place it on PATH." >&2
    exit 1
    ;;
esac

echo "installed: $(zpaqfranz --version | head -n1)"
echo "note: minimum recommended version is ${MIN_VERSION}"
