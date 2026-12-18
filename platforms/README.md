# CrownOS profiles for existing Linux installations

Each archive contains a static Linux assistant and a compiler profile. Run it
as your normal user. Keep the `profile` directory beside `crown-migrate`.

1. Check the SHA-256 hash with the release's `SHA256SUMS`. Extract one archive.
2. Run `./crown-migrate plan --defaults`. Check the hardware match and file list.
3. Run `./crown-migrate apply` for just the build profile. Add `--defaults` to
   link missing CrownOS desktop settings into your user configuration.
4. Use the commands printed by the assistant for a single Cargo or makepkg build.
5. Run `./crown-migrate rollback` from the original directory to remove that
   profile and its links. If profile files have changed, save your changes
   separately and restore the original files before you retry.

The assistant writes under `$XDG_CONFIG_HOME/crownos` or `~/.config/crownos`.
It skips existing desktop settings. Each new link points into the installed
profile. To customize one, replace the link with your own file. The defaults
refer to CrownOS programs and artwork, so use them on a system with the
CrownOS desktop. The assistant does not install packages, edit the system
compiler configuration, resize disks, change firmware or replace the kernel.

## Choose a profile

| Platform | Conservative choice | Tuned choices |
| --- | --- | --- |
| x86-64 | `x86-64` | `x86-64-v2`, `x86-64-v3`, `x86-64-v4`, `znver1` through `znver5` |
| Apple Silicon Linux | `mac-arm64` | `mac-m1`, `mac-m2`, `mac-m3`, `mac-m4` |
| Snapdragon Linux | `snapdragon-arm64` | `snapdragon-x` for X1E80100 and X1P42100 |

Use the baseline if you are unsure. Zen numbers identify AMD CPU generations.
They do not refer to the Linux Zen kernel. ARM requires a supported device
tree. Check `profile/profile.json` for the board list. These builds require
a working Linux installation with its own drivers. Apple Silicon builds run
on Linux, including Aurora Alarm. They cannot run on macOS.

## Build a component

Install Clang 19 or newer, LLVM tools, LLD and the Rust toolchain for your
component. Use Arch makepkg for PKGBUILDs. For example, after applying the
x86 baseline, run one of these commands from the component directory.

```sh
profile="${XDG_CONFIG_HOME:-$HOME/.config}/crownos/profiles/x86-64"
cargo --config "$profile/cargo.toml" build --release --locked
makepkg --config "$profile/makepkg.conf"
```

The Cargo profile targets the native Linux GNU toolchain. Environment
variables such as `RUSTFLAGS` can override Cargo settings. The makepkg profile
sources the machine and user configurations, then sets Clang, LLD, ThinLTO
and CPU flags. It uses the bundled multithreaded Zstandard compressor. Some
packages require GCC or disable LTO. Build those with their usual settings.
Keep tuned packages on matching hardware. Arch package names alone do not
record the required CPU features.

`profile/desktop.list` is a reference list from the CrownOS ISO with platform
exclusions. Check availability on your distribution before using any entry.
The list is never passed to a package manager by the assistant.

## Profile-guided optimization and BOLT

The two Linux programs in this archive have already been optimized. Check
`optimization.json` for the training target, feedback hashes, BOLT layout
method and final SHA-256 of each executable. The assistant targets the
baseline CPU for its architecture. The compressor targets the CPU you
selected. On the release builder, x86-64-v4 uses x86-64-v3 training, and
Zen 4 and Zen 5 use Zen 3 training. These builds transfer function names
instead of branch offsets. The x86 assistant also uses function order to
keep its position-independent executable format.

For other applications, collect fresh data from a workload that represents
your users. Use the same source, compiler, CPU profile and build options in
both passes. Do this per application. The bundled programs' training data
will not help an unrelated application. The examples below use a native
Linux GNU build with a normal dynamically linked executable. Use a new
temporary directory for each build.

### Clang and makepkg

Set `profile` to the profile folder you installed. Install the matching
Clang profiling runtime and LLVM tools. Run these commands from a trusted
PKGBUILD directory.

```sh
work=$(mktemp -d)
mkdir "$work/raw" "$work/first" "$work/second"
PKGDEST="$work/first" CROWN_PGO_GENERATE="$work/raw" \
  makepkg --config "$profile/makepkg.conf" --cleanbuild
```

Run the instrumented program from the first package staging tree with your
workload. Check that it wrote `.profraw` files. Then run the second pass.

```sh
llvm-profdata merge "$work/raw" -o "$work/clang.profdata"
PKGDEST="$work/second" CROWN_PGO_USE="$work/clang.profdata" CROWN_BOLT=1 \
  makepkg --config "$profile/makepkg.conf" --cleanbuild
```

The two PGO variables affect Clang and Clang++. Set only one at a time.
Use an absolute path without spaces. `CROWN_BOLT=1` keeps relocation
records and symbols for the next step. Check that the recipe honors these
flags. Run the BOLT pass on the staged executable before you sign or
distribute a package. Repackage the optimized file in the package recipe.

### Rust and Cargo

Install `llvm-tools-preview` with rustup. Set `app` to the name of your
binary and `profile` to the installed profile folder. Start in the Rust
workspace. Unset any conflicting Rust flag overrides.

```sh
work=$(mktemp -d)
target=$(rustc -vV | sed -n 's/^host: //p')
profdata="$(rustc --print sysroot)/lib/rustlib/$target/bin/llvm-profdata"
cargo --config "$profile/cargo.toml" \
  --config "target.$target.rustflags=['-Cprofile-generate=$work/raw']" \
  build --locked --release --target "$target" --bin "$app"
binary="$PWD/target/$target/release/$app"
```

Run `"$binary"` with your workload. Then use the profile to build a
binary with the symbols and relocations BOLT needs.

```sh
"$profdata" merge "$work/raw" -o "$work/rust.profdata"
cargo --config "$profile/cargo.toml" --config 'profile.release.strip=false' \
  --config "target.$target.rustflags=['-Cprofile-use=$work/rust.profdata','-Clink-arg=-Wl,--emit-relocs']" \
  build --locked --release --target "$target" --bin "$app"
```

### Optimize the final layout

Set `binary` to the absolute path of the unstripped PGO executable. Use
LLVM BOLT and the corresponding instrumentation runtime for your CPU.

```sh
llvm-bolt "$binary" --instrument --instrumentation-file="$work/app.fdata" \
  --instrumentation-binpath="$work/instrumented" -o "$work/instrumented"
```

Run `"$work/instrumented"` with your workload. Keep the PGO executable
unchanged. Confirm the profile is nonempty, then optimize that same file.

```sh
test -s "$work/app.fdata" && llvm-bolt "$binary" --data="$work/app.fdata" \
  --reorder-blocks=ext-tsp --reorder-functions=cdsort -o "$work/optimized"
```

Test and benchmark `"$work/optimized"` against the original build before
shipping it. Strip symbols only after BOLT. For static musl tools, use
the CrownOS release builder's sampling procedure.
