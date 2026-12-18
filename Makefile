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
.PHONY: all host $(TARGETS) list clean distclean

all: $(TARGETS)

host:
	$(PYTHON) build/build.py --host

$(TARGETS):
	$(PYTHON) build/build.py $@

list:
	$(PYTHON) build/build.py --list

clean:
	rm -rf dist

distclean: clean
	rm -rf build/.mamba third_party/cache
