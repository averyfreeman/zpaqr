# zpaqr build targets.
#
# These build the zpaqfranz runtime and its vendored SFTP libcurl for a named
# platform.  The real logic lives in build/build.py (Python, not shell).
#
#   make                  build for the host platform (default)
#   make host             same as `make`
#   make aarch64-darwin   native macOS arm64
#   make x86_64-linux-gnu cross-compiled with zig (run this on a Linux host or CI)
#   make all              every target
#   make list             show targets
#   make clean            remove dist/
#   make distclean        also remove caches

PYTHON ?= python3
TARGETS := aarch64-darwin x86_64-linux-gnu

.DEFAULT_GOAL := host
.PHONY: all host $(TARGETS) list packages clean distclean

all: $(TARGETS)

host:
	$(PYTHON) build/build.py --host

$(TARGETS):
	$(PYTHON) build/build.py $@

list:
	$(PYTHON) build/build.py --list

# Build host-appropriate installers from the built runtime (pkg+tarzst on
# macOS; deb+rpm+tarzst on Linux). Formats whose tools are missing are skipped.
packages:
	$(PYTHON) packaging/build_packages.py --outdir dist/packages

clean:
	rm -rf dist

distclean: clean
	rm -rf build/.mamba build/.curl build/.pkgwork third_party/cache
