default:
    @just --list

# Clone components and every repository they need: just setup crownbar [crowndock ...]; no name clones all
setup *components:
    scripts/setup.sh {{components}}

# Show branch, upstream distance and local changes of each cloned component
status:
    scripts/status.sh

# Fast-forward each cloned component to its upstream
pull:
    scripts/pull.sh

# Build and run a component binary: just run crownbar, just run crownpaper/crownpaper-video [ARGUMENT...]; -r builds with --release
[positional-arguments]
run target *arguments:
    scripts/run.sh "$@"

# Check that Crown-OS git dependencies are patched to local clones and that Cargo resolves each component
check:
    scripts/check.sh

# Check for the tools the workspace and the ISO build need
doctor:
    scripts/doctor.sh

# Print the pacman packages CI installs for the cloned components
packages:
    scripts/packages.sh

# Add a Crown-OS repository as a submodule: just add suja, or just add lls-protocol llts-protocol
add repository directory="":
    scripts/add.sh {{repository}} {{directory}}

# Stage the submodule pointers at the tip of each remote branch (maintainers)
bump:
    scripts/bump.sh

# Show the CPU profiles from the three sibling platform repositories
platforms:
    python3 scripts/build_platforms.py --list

# Build the Linux migration kit for all profiles or the named profiles
[positional-arguments]
platform-build *arguments:
    python3 scripts/build_platforms.py "$@"

# Verify all release archives, including migration and rollback
platform-check:
    python3 tests/verify_release.py dist

# Test the native assistants, installation images, signed catalog and updates with fixtures
distribution-check:
    scripts/distribution/check.sh

# Run the non-writing migration wizard probe in a private desktop
distribution-smoke:
    cargo build --locked --manifest-path migration-assistant/Cargo.toml -p migration-assistant
    python3 crownui/scripts/nested-test.py migration-assistant/target/debug/migration-assistant --smoke-test

# Render the live installer's fixture pages without running its installer engine
distribution-render:
    #!/usr/bin/env bash
    set -euo pipefail
    export CROWNOS_INSTALLER_RENDER_DIR="$PWD/target/distribution/screens"
    mkdir -p "$CROWNOS_INSTALLER_RENDER_DIR"
    test_args=(--manifest-path crownos-installer/Cargo.toml --locked -p crownos-installer --bin crownos-installer)
    cargo test "${test_args[@]}" --no-run
    python3 crownui/scripts/nested-test.py cargo test "${test_args[@]}" ui::window_tests::render_every_page -- --ignored --exact
