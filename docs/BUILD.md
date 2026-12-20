# Building zpaqfranz and a minimal libcurl

`zpaqr` builds both its `zpaqfranz` runtime (**Option C**) and its SFTP-capable
`libcurl` (**Option D**) from pinned sources. Nothing is taken from the host but
the C/C++ compiler. See `docs/ZPAQFRANZ_OPTIONS.md` for the analysis behind this.

The libcurl build is deliberately **minimal**: SFTP via `libssh2` only, with
TLS, `libpsl`, `nghttp2`, GSSAPI, zlib, brotli and zstd disabled. That avoids
`libpsl` pulling in ICU, which is ~32 MiB of dead weight for a backup tool.

## Targets

| Target | Platform | zpaqfranz | libcurl |
|---|---|---|---|
| `aarch64-darwin` | macOS arm64 | Apple `clang++` | native `clang` |
| `x86_64-linux-gnu` | Linux x86-64, glibc | native `c++` on Linux, `zig` when cross | native `cc` on Linux, `zig` when cross |

Each target produces:

```
dist/<target>/bin/zpaqfranz     built from pinned source, -DSFTP, stripped
dist/<target>/lib/              libcurl + libssh2 + libcrypto + libz  (~7 MiB)
dist/<target>/manifest.json     versions, hashes, resolved packages
```

## Prerequisites

- Python 3.11+ (the build driver uses only the standard library)
- `cmake` (builds libcurl)
- [`micromamba`](https://mamba.readthedocs.io) (fetches `libssh2` headers/libs)
- macOS: Xcode command line tools (`clang++`, `otool`, `strip`)
- Linux: a C/C++ toolchain
- Cross-compiling the Linux target from macOS: [`zig`](https://ziglang.org)

```sh
brew install cmake micromamba zig
```

## Usage

```sh
make                  # build for the host platform (default)
make host             # same as `make`
make aarch64-darwin   # explicit
make x86_64-linux-gnu # on a Linux host, or cross-compiled with zig
make all              # every target
make list             # show targets
make clean            # remove dist/
make distclean        # also remove caches
```

Or drive it directly:

```sh
python3 build/build.py --host
python3 build/build.py --source /path/to/zpaqfranz.cpp aarch64-darwin
```

## How it works

1. **Sources** — `zpaqfranz.cpp` is pinned to `66.5`
   (`sha256 f087e208…b24b17`) and `curl-8.24.0.tar.gz` to
   `sha256 87967835…f15ef4`. Both are cached in `third_party/cache/` (gitignored).
2. **zpaqfranz** — `-O2 -std=c++11 -Dunix -DNOJIT -DSFTP -pthread`, then
   stripped. `-DNOJIT` avoids the x86 JIT; `-DSFTP` compiles in the SFTP path.
3. **Build deps** — `micromamba create --download-only libssh2` for the target
   subdir pulls `libssh2` plus its crypto (`openssl`) and `zlib`. Headers and
   libraries come from the extracted packages.
4. **libcurl** — CMake build against that `libssh2`, with `CURL_ENABLE_SSL=OFF`,
   `CURL_USE_LIBPSL=OFF`, `USE_NGHTTP2=OFF`, `USE_LIBIDN2=OFF`, `CURL_ZLIB=OFF`,
   `CURL_USE_GSSAPI=OFF`, LDAP disabled. `CMAKE_INSTALL_RPATH=@loader_path`
   (macOS) / `$ORIGIN` (Linux) so the bundle is relocatable.
5. **Vendor the runtime** — the built libcurl is copied as `libcurl.dylib` /
   `libcurl.so`, and its dependency closure (`libssh2`, `libcrypto`, `libz`) is
   resolved and copied. System libraries are never vendored.
6. **Verify** — every vendored library's dependencies must resolve within the
   bundle or to a known system library, or the build fails.
7. **Manifest** — records both source hashes, compile flags, resolved conda
   packages, binary hash, and library inventory.

## Runtime use

`zpaqfranz` loads `libcurl` at run time (`dlopen`), so SFTP works only when the
process can find the vendored libcurl. `zpaqr.zpaqfranz.Zpaqfranz` prepends the
bundle's `lib/` to `DYLD_LIBRARY_PATH` (macOS) or `LD_LIBRARY_PATH` (Linux)
automatically:

```python
from zpaqr.zpaqfranz import Zpaqfranz
from zpaqr.platform import default_binary, default_lib_dir

engine = Zpaqfranz(str(default_binary()), lib_dir=default_lib_dir())
assert engine.sftp_available()
```

`python -m zpaqr doctor` reports the detected binary, libcurl dir, and SFTP
availability. The CLI auto-detects `dist/<target>/`; override with `--lib-dir`.

## Notes and limitations

- **Bundle size ~7 MiB**, of which ~5 MiB is `libcrypto` (the crypto backend
  libssh2 needs). Everything else — ICU, libpsl, nghttp2, krb5, zstd — is gone.
- **`libcrypto` is effectively irreducible while ed25519 is required.** libssh2's
  **mbedTLS and libgcrypt backends have no ed25519 support** (only the OpenSSL
  backend does), so an ed25519 key fails to authenticate with them. A minimal
  OpenSSL build (`no-legacy no-idea no-cast no-bf no-ripemd no-whirlpool …`)
  only shrinks `libcrypto` from ~4.8 MiB to ~4.4 MiB. See the note below.
- **No TLS.** libcurl is built without an SSL backend, so only SFTP (and other
  libssh2 protocols) are available. Re-enable OpenSSL if HTTPS features such as
  zpaqfranz `cloud`/`update` are needed later.
- **Linux glibc floor** is 2.0.0 (zig's default when cross-compiling), so the
  binary runs on any modern glibc distribution.
- **Linux is not built or run on this macOS workstation.** The target is defined
  so it can be built natively on the Linux hosts where the program will be
  installed. The cross-compile path (zig) is present but unverified.

## See also

- `docs/PACKAGING.md` — building installers (`.pkg`, `.deb`, `.rpm`, `.tar.zst`).
- `.github/workflows/ci.yml` — build + test on Linux and macOS.
- `.github/workflows/release.yml` — build installers and attach them to a release.

## Follow-ups

- ~~Shrink `libcrypto` via mbedTLS~~ — **investigated, not viable.** libssh2's
  mbedTLS/libgcrypt backends lack ed25519; a minimal OpenSSL build saves <0.5 MiB.
  `libcrypto` stays the backend.
- ~~Add a Linux CI job~~ — done (`ci.yml`).
- **Notarize** the macOS `.pkg`/binary (the `.pkg` builds unsigned today; a
  Developer ID is required only for notarization — issue #8).
