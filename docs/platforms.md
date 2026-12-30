# Build and release Linux profiles

The workspace coordinates four repositories. Keep them side by side. The
[profile guide](../platforms/README.md) describes installation and rollback.

| Repository | Shared or platform files |
| --- | --- |
| `Crown-OS/crownos` | `config/` templates, `platforms/` assistant, build, tests and release workflow |
| `Crown-OS/crownos-x86` | x86-64 levels and AMD Zen profiles |
| `Crown-OS/crownos-mac` | Apple SoCs, page alignment, existing Aurora package exclusions |
| `Crown-OS/crownos-snapdragon` | Qualcomm boards, Arm atomics and package exclusions |

The builder combines `packages/desktop.list` and the matching
`packages/platforms/<id>/platform.list` in `crownos-iso`. It then removes
the profile exclusions. This preserves the boot manager on an existing
Linux installation. The builder also copies the six RON defaults from
`crownos-iso`. It applies each platform's `config/build.patch` to a
temporary copy of the common configuration. This keeps a single source for
the desktop defaults and leaves ISO package pins intact. Use `platform.toml`
to select CPU models. AArch64 profiles need a device tree match.

The existing `migration-assistant` component stages a live installer. The
profile assistant is a separate CLI for a running Linux system. It never
invokes that installer. The Mac image and package workflows continue to use
Aurora and `crownos-mac-patches` for board support.

## Local build

Use x86-64 Linux. The release job uses Debian 13 with LLVM 19, Rust
1.100.0 and QEMU user mode. On a Debian build machine, use the following
packages. Keep the ARM64 libraries in their own directory.

```sh
sudo dpkg --add-architecture arm64
sudo apt-get update
sudo apt-get install git just build-essential python3-venv rustup qemu-user zstd \
  clang-19 llvm-19 lld-19 bolt-19 libbolt-19-dev libclang-rt-19-dev
tools=$(mktemp -d)
(
  cd "$tools" || exit
  apt-get download libbolt-19-dev:arm64 libclang-rt-19-dev:arm64
  for archive in *_arm64.deb; do dpkg-deb -x "$archive" arm; done
)
export CROWN_ARM64_LLVM_LIB="$tools/arm/usr/lib/llvm-19/lib"
export PATH="/usr/lib/llvm-19/bin:$PATH"
```

Download or clone all four repositories. From the directory that contains
them, run these commands.

```sh
cd CrownOS
git submodule update --init --remote -- crownos-iso
rustup component add llvm-tools-preview
rustup target add x86_64-unknown-linux-musl aarch64-unknown-linux-musl
python3 -m venv .venv
. .venv/bin/activate
python -m pip install ziglang==0.15.2
export ZIG="$(python -c 'import pathlib, ziglang; print(pathlib.Path(ziglang.__file__).parent / "zig")')"
just platforms
just platform-build
just platform-check
```

For one build, use `just platform-build --output /tmp/crown-zen3 znver3`.
Use an empty output directory. The default is `dist/`. Set `--jobs 1` to
limit concurrent compressor builds. Run one release builder per working
tree. The builder checks the SHA-256 hashes of Zstandard 1.5.7 and LLVM
compiler-rt 19.1.7 before extraction. The pinned Zig distribution supplies
musl headers. Rust's target packages supply the musl startup files and
static libc. LLVM 19 builds the compressor with ThinLTO and `-O3`.

## Training and post-link optimization

1. Build the matching musl profile runtime from LLVM source for each
   architecture. Train Clang on compression and decompression of the
   upstream Zstandard C sources in stable path order. Check the round
   trip and merge the frontend counts with LLVM 19. Profile mismatches
   stop the release build.
2. Run the Rust assistant with plan, apply and rollback in an isolated
   user directory. Use a device tree fixture on ARM64. Merge its counts
   with the LLVM tools that ship with the pinned Rust compiler.
3. Rebuild both programs with PGO. Keep symbols and link with
   `--emit-relocs`. Instrument the linked code with BOLT. The static
   runtime samples once per second. The builder lets it collect the
   final counters before it reaps each short-lived program. Merge the
   samples, apply ExtTSP block layout and CDSort function layout, then
   strip symbols. QEMU executes target code on the x86-64 runner.
4. Use only measured function order for the x86 assistant's final PIE.
   BOLT 19 cannot instrument the self-relocating musl PIE directly, so
   a fixed-address copy supplies the names. For AVX-512 compressors,
   x86-64-v3 supplies Clang counts and function order to x86-64-v4.
   Zen 3 supplies them to Zen 4 and Zen 5. Each build still uses the
   requested CPU flags. The builder never applies branch offsets to a
   different binary. A single-target build trains its prerequisites.
5. Store a report in each archive as `optimization.json`. It records the
   PGO source, the layout method, measured counts and SHA-256 digests.
   The test checks the reported binary hashes, BOLT sections and absence
   of training counters. Work files remain under `.build/feedback/`.

The user guide includes opt-in instructions for other Cargo and makepkg
builds. Performance depends on the workload. Measure on the target CPU
before making speed claims.

## Measure compressor speed

After a build, select a profile that matches the build machine. Use a
representative file outside the training set. For example, on Zen 3 use
the following command with an uncompressed package archive.

```sh
python3 scripts/benchmark_compressor.py znver3 /path/to/package.tar > results.json
```

The script builds a control with the same compiler, CPU flags and ThinLTO.
It omits PGO and BOLT for the control. Both programs must pass a round
trip. The script times both programs on one logical CPU at compression
level 3. It alternates the order and discards two warm-up runs. Check
the median and each of the 16 measurements in milliseconds. Set
`--runs` to change the sample count. The script needs temporary disk
space for the compressed file and its restored copy.

Run the following checks in `platforms/` when the assistant changes.

```sh
cargo fmt --check
cargo build --all-targets --locked
cargo clippy --all-targets --locked -- -D warnings
cargo test --locked
```

The release test checks the inventory, hashes, ELF architecture, compiler
settings and desktop defaults. It uses temporary user folders for plan,
apply, repeat apply, conflict and rollback tests. It uses QEMU and CPU or
device tree fixtures for hardware that is absent. QEMU user mode cannot
test the boot process or drivers. The test skips execution of AVX-512
compressors when the machine does not match. Run these on compatible
machines before marking them hardware tested.

## Publish Linux profiles and installation media

1. Put the platform changes on the three `main` branches first. The base
   workflow needs read access to each public repository in the same GitHub
   organization. Run **Linux platform profiles** on a branch for a test
   build. It uploads an Actions artifact without publishing a release.
2. Push a `profiles-v*` tag such as `profiles-v0.1.0` in the base repository.
   The workflow checks out the three platform branches once and records
   their exact commits and the ISO and base commits in `SOURCES`. It builds
   all targets and runs the tests before publication.
3. After the base release is available, use its `SOURCES` file to place the
   same tag on the indicated Mac commit. The Mac workflow checks
   the commit and the SHA-256 file before it
   publishes the same 16 archives. Never move a published tag. Use a new
   version for changes.

The platform jobs only need write access to their own releases. Profile
tags are separate from Mac image and package tags. The Mac installer
continues to use the latest image. Each archive contains its own guide,
licenses, assistant and build files. SHA-256 checks detect corruption.
Obtain the checksums from a trusted release.

The x86 repository publishes installation media only. Its `iso-v*`
workflow verifies the matching official ISO and splits large files for
GitHub. The release links to the full image. The Snapdragon repository
supplies board settings and patches. Leave it untagged until installation
media are ready.

## Component binaries

The component repositories use a `linux-binaries` branch and `linux-v*`
tags. The caller in each repository pins the reusable `component.yml`
workflow by commit. Start a new build from the desired source revision
with the caller included. Check the shared workflow revision before
pushing a new tag. The release job needs both native builds to pass.

Each release contains nine x86 profiles, a shared ARM64 baseline, four
Apple CPU profiles and a Snapdragon X profile. The final Rust targets
use CPU-specific code generation. The dependencies use the native
architecture baseline. Each archive records the build target, source
revisions and Cargo lockfile. Use the matching system libraries and
component resources. Compiling an installer for a CPU does not add boot
support. Component builds do not use the migration tools' PGO data.

The ISO recipes and snapd use separate `packages-v*` tags. The optional
NVIDIA provider uses `cuda-v*` in crowndictator. These releases leave
the signed package channel and the ISO manifest pins unchanged.
