# Build and qualify CrownOS installation media

Use the **Build a CrownOS distribution candidate** workflow in this repository
to produce a testable release. The separate **Promote a qualified distribution**
workflow in `crownos-iso` is the only step that changes the signed download
catalog. The workflows do not install an operating system on the build host.

## Download choices

| User selection | Source system and CPU | Assistant | Image platform and boot method |
| --- | --- | --- | --- |
| Windows x86 | Windows x86-64 | Signed EXE | `x86_64` UEFI ISO |
| Windows ARM | Windows ARM64 | Signed ARM64 EXE | `arm64` UEFI ISO |
| Linux ARM | Linux AArch64 | Native tar.zst | `arm64` UEFI ISO |
| Linux x86 | Linux x86-64 | Native tar.zst | `x86_64` UEFI ISO |
| Mac M series | macOS on Apple silicon | Notarized PKG | `apple-silicon` signed Aurora catalog and pinned payload |
| Intel Mac | macOS on Intel | Notarized Intel PKG | `mac-intel` external UEFI ISO for listed non-T2 Macs |
| Snapdragon | Windows ARM64 or Linux AArch64 | Signed ARM64 EXE or native tar.zst | `snapdragon` UEFI ISO with board-specific device trees |

The five image targets serve eight host combinations. Windows and Linux
on the same hardware boot the same tested CrownOS bytes. They need different
assistants for disk layout, permissions and firmware. The Snapdragon download
asks which OS is running. The PC helpers use CrownUI on both CPU families.
The Mac packages keep the native installer and its signed helper. No path
supports 32-bit processors.

Use this flow to install beside the source OS. It does not import accounts,
credentials or documents from that OS. The existing [Linux profile tools](platforms.md)
apply changes to a running Linux system and have their own release process.

## 1. Prepare the components

1. Check out the component repositories `crownos-install-common`,
   `crownos-arm` and `crownos-mac-intel`. Use `just setup <component>`
   to fetch a missing checkout. Confirm that each release uses a published
   commit. The build records these commits in `sources.json`.
2. Merge [the common libraries](../crownos-install-common/README.md) before
   their consumers. Keep CrownUI and its siblings available on `main`.
   Merge the package lists under `crownos-iso/packages/platforms` before
   building the [existing Linux profiles](platforms.md) from this workspace.
   Release and pin the matching live installer, setup application and updater
   before tagging the new ISO. Earlier release pins cannot supply a version 2
   handoff or the platform-specific update code.
3. For native components, set `CROWNOS_ARM64_BUILD_IMAGE` to an Arch Linux ARM
   container reference that ends with `@sha256:<64 lowercase hex digits>`.
   Use the repository or organization variable for the component workflows
   and this workspace. Build the component tag on each native CPU. The
   [manifest](../crownos-iso/components.toml) records each version and file hash.
   Keep the x86 and ARM packages at the same component tag.
   If you use the independent `packages-v*` channel, update the pinned
   `arch-extras.yml` reference in `crownos-iso/.github/workflows/native-packages.yml`
   to the merged workspace commit before you tag. The image workflow builds
   the local recipes from the exact ISO tag.
4. Run `crownos-iso/scripts/pin-arm.py --audit`. Use its default dry run
   to check the downloads. Use `--output PATH` for a proposed manifest in a
   new file and review it before adoption. A missing required package blocks
   the image. Leave unsupported optional components out. Use
   `CROWNOS_PLATFORM=snapdragon crownos-iso/scripts/manifest.sh unpinned`
   to check a specific platform. The first audit of 33 component releases
   found 28 required and eight optional ARM packages missing. Run the audit
   again after the component releases.
5. Check the device lists in `crownos-arm/media.toml`,
   `crownos-snapdragon/media.toml` and `crownos-mac-intel/media.toml`.
   Record real device evidence before changing a candidate to verified.
   Check the firmware and device trees against the pinned kernel. The
   [ARM build guide](../crownos-arm/docs/media.md) describes the lock files.
   A board with the same CPU is not evidence for another board. The initial
   generic ARM list covers QEMU `virt` for testing. It does not qualify a
   physical computer. The Snapdragon and Intel Mac lists also start with
   candidates. On ARM PCs, include a tested DMI product name for Windows
   in the requested models. The build limits the Windows list to products
   from the image's `windows-models` file. Linux also accepts board IDs
   from device trees. This keeps the two ThinkPad T14s display variants
   separate on Linux and unavailable on Windows.
   To test an Intel Mac before the first stable release, use
   `CROWNOS_PLATFORM=mac-intel crownos-iso/scripts/build-mac-intel.sh --include-candidates`
   on the [Intel builder](../crownos-mac-intel/README.md). Test this image
   privately. The Mac installer accepts stable catalog entries only.
6. Tag `crownos-iso` with the intended version. Use the same version for
   the [Apple silicon release](../crownos-mac/.github/workflows/release.yml).
   Its reviewed `config/release-lock.json` binds the Aurora image, ISO commit,
   package set, minimum installer version and qualified models. Generate
   this file only after the [Mac qualification steps](../crownos-mac/docs/release.md).
   Keep the Aurora trust root independent of the
   distribution catalog key.

## 2. Configure the builders

Set `CROWNOS_CATALOG_PUBLIC_KEY` to the same 64 lowercase hex digits for the
workspace, Mac installer and publisher. Set `NEXT_PUBLIC_CROWNOS_CATALOG_PUBLIC_KEY`
to that value in the website build. Only the publisher needs the distribution
signing seed. Do not put any signing secret in a repository, command line or
build artifact.

- **Windows** uses the `distribution-build` environment. Configure
  `CROWNOS_WINDOWS_PFX` with the base64-encoded code signing certificate and
  `CROWNOS_WINDOWS_PFX_PASSWORD` with its password. Configure
  `CROWNOS_ANGLE_X64_URL`, `CROWNOS_ANGLE_X64_SHA256`, `CROWNOS_ANGLE_ARM64_URL`
  and `CROWNOS_ANGLE_ARM64_SHA256` for the approved runtime archives. Each ZIP
  must contain the DLLs and license at its root. The package script checks
  each binary's CPU and verifies the installer signature.
- **Linux** uses the native Ubuntu runner and the pinned static Impeller SDK.
  See [PC packaging](../migration-assistant/packaging/README.md) and
  [the host requirements](../migration-assistant/README.md).
- **Mac** uses the [Apple signing environment](../crownos-mac-installer/macOS/docs/release.md).
  Run `release-app.yml` on the protected branch or on a version tag. Record
  its run ID. Both packages come from this run. Pin the shared library commit
  in `CROWNOS_INSTALL_COMMON_REF`. To include the CrownUI launcher on both
  Mac architectures, set `CROWNOS_LAUNCHER_SOURCES` to the seven repository
  commits from the PC build's `sources.json`, as the Mac guide describes.
  Use the same common library commit. The Swift app can also run directly.
  It checks the release again before it starts privileged work.
- **ISO** needs the armored public key in `CROWNOS_ISO_PUBLIC_KEY` for the x86
  release signature. Set `CROWNOS_SOURCES_TOKEN` for cross-repository Actions
  reads when required. The build assumes the sibling Git repositories can be
  cloned with read access. Run privileged image builds only on disposable
  hosted runners. The app and signing jobs do not need a privileged container.

## 3. Build the candidate

Run `.github/workflows/distribution-build.yml` on `main` once per image
platform. Give it the numeric version without `v`, the status, an array of
exact models and an array of limitations. Only the generic PC can use `[]`
for models. Mac installers accept stable releases only. For a PC preview,
start the assistant with `--preview` after reading the limitations. A status
on a candidate does not make it public.

- For `x86_64`, provide `image_run` from the successful tagged ISO release.
  The build checks the release commit, ISO signature, checksum and exact
  repository package set. It reuses those files.
- For `arm64`, `snapdragon` and `mac-intel`, the native builder resolves the
  tagged package set and builds the ISO. It checks requested models against
  the image's approved list. The PC jobs read the kernel and SquashFS from
  the completed ISO.
- For either Mac, provide `app_run`. The job checks the run, public key,
  installer files and platform. For Apple silicon it also reads the matching
  versioned signed Aurora catalog.

The `sources` artifact records the workspace and sibling commits. The
`distribution-<platform>` artifact contains the user-facing files, the
release metadata and, for PCs, the signed-catalog payload tree. The
`repo-<platform>` artifact holds the exact package files for promotion.
Apple silicon publishes packages through the Aurora pipeline. Save the
candidate and repository digests printed by the jobs.

## 4. Test and promote

On the development machine, use `just distribution-check` for the shared
libraries, cross-language catalog checks, staging, live installer, updater,
media and package tests. Use Rust, a C compiler, Node 24.2 or newer, Python
3.11 or newer with `cryptography`, jq, libarchive, zstd and the native
dependencies of the components.
The package tests use temporary directories. For the full Arch and UKI tests
install makepkg, fakeroot, pacman, ukify and the ARM EFI stubs. Run
`just distribution-smoke` on a Wayland host with Crownpositor. This last
command uses synthetic data and has no real installation or reboot action.
With uv, you can supply the Python package in a temporary environment with
`uv run --no-project --with cryptography just distribution-check`.
To include the website's catalog parser and signature checks, install Bun
and run `CROWNOS_TEST_WEBSITE="$PWD/../website" just distribution-check`
with the website checkout at that path.

To check the installed Snapdragon kernel and its rollback copy, extract the
ARM kernel package under `$CROWNOS_ARM_FIXTURES/linux` and systemd under
`$CROWNOS_ARM_FIXTURES/systemd`. The test uses `linux/boot/Image`,
`linux/boot/dtbs` and `systemd/usr/lib/systemd/boot/hwids/aa64`. Put
`fdtget` on `PATH`. If needed, set `CROWNOS_UKIFY` to the ukify executable
and `CROWNOS_UKI_STUBS` to the directory with the ARM EFI stubs. Run
`just distribution-check` again. This test uses a synthetic initramfs.

Run `just distribution-render` to render the live installer pages to
`target/distribution/screens`. This test needs an EGL driver. NVIDIA
620.85.02 crashed on exit in `libnvidia-eglcore` on the development host.
For a separate Mesa software run on Arch, use the following command.

```sh
__EGL_VENDOR_LIBRARY_FILENAMES=/usr/share/glvnd/egl_vendor.d/50_mesa.json \
    LIBGL_ALWAYS_SOFTWARE=1 just distribution-render
```

Before publication, test an installation on each listed host and model with
approved disposable storage. Boot the original OS, verify its files, and
test interruption, recovery, update and rollback. Check the Mac boot policy,
external media, hardware, graphics, suspend and networking. Record the
observations against the exact candidate digest. Follow the
[promotion procedure](../crownos-iso/qualifications/README.md). Supply
`Crown-OS/crownos`, the candidate run ID and the platform. Use bootstrap
only for the first catalog. Missing evidence blocks the release.

The catalog switches only after its bytes and mirrors pass verification.
Keep the original x86 URLs during the transition. The updater reads the
[installed platform](../crownos-iso/docs/platforms.md) and refuses packages
for another target. It also refuses a release that omits the platform
package, except for legacy x86 releases without an architecture.
Use the [updater guide](../crownos-update/README.md) to check recovery for
each platform. ARM64 and Snapdragon use systemd-boot and require Secure Boot
to be off for the current unsigned boot files. Apple silicon can download
updates. The updater blocks installation until the Aurora recovery path
is qualified. Use the [Mac migration guide](../crownos-mac/docs/release.md)
for earlier testing installations.

Recover a failed installation from its journal. Never
repeat a pending resize or a firmware operation. To withdraw defective
release bytes, publish a corrected, qualified version and use the installed
system's rollback procedure on affected devices.

## Initial validation on 2026-12-30

These checks used test keys and disposable fixtures. They do not qualify a
release. Never copy these results into a hardware report.

- **Catalog and installer.** A signed test catalog passed through the
  publisher, the website and the native selector for all eight host and
  target combinations. The tests also checked rejection of changed data.
  The CrownUI wizard ran inside a nested Crownpositor. The live installer
  rendered 14 screens with Mesa.
- **Boot media.** In QEMU, reduced ARM64, Snapdragon and Intel Mac images
  reached the live root through UEFI. The images contained synthetic
  CrownOS packages. They did not run the full desktop or installer.
  The installed-kernel test used the real ARM kernel and a synthetic
  initramfs. The image contained the five candidate Snapdragon device
  trees. The rollback copy matched the original byte for byte.
- **Native builds.** Rust checks covered both Windows and both Mac CPU
  targets and Linux ARM64. Linux x86-64 was the development host. Native
  Windows and Mac builds, signing, notarization and hardware tests remain
  open. The Mac launcher is optional until it passes on both CPU families.

For the first public release, complete the component and signing steps
above. Repeat the tests on the **full** images, including an install beside
the original OS, and attach the device reports to the exact build. Keep
the existing x86-64 download available until the signed catalog is live.
