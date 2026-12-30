#!/usr/bin/env bash
# Exercise the signed handoff and the release tools on fixture data.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."
export PYTHONDONTWRITEBYTECODE=1
native=(-p migration-assistant -p migration-distribution -p migration-app -p migration-payload
        -p migration-platform-linux -p migration-platform-windows -p migration-preflight
        -p migration-oobe -p migration-staging -p migration-nvram -p migration-disk)
common=crownos-install-common/Cargo.toml
assistant=migration-assistant/Cargo.toml

cargo fmt --manifest-path "$common" --all --check
cargo fmt --manifest-path "$assistant" -p migration-assistant -p migration-distribution --check
cargo test --locked --manifest-path "$common" --workspace
cargo test --locked --manifest-path "$assistant" "${native[@]}"
cargo test --locked --manifest-path crownos-installer/Cargo.toml --workspace
cargo test --locked --manifest-path crownos-update/Cargo.toml --workspace
cargo build --locked --manifest-path "$common" -p install-ffi
directory=$(cargo metadata --locked --no-deps --manifest-path "$common" --format-version 1 | jq -er .target_directory)
cc -I crownos-install-common/crates/install-ffi/include tests/select_release.c \
    "$directory/debug/libinstall_ffi.a" -ldl -lpthread -lm -o "$directory/debug/select-release"
CROWNOS_TEST_FFI="$directory/debug/select-release" node --test tests/distribution.mjs
node --test crownos-iso/tests/distribution-*.mjs
projects=(crownos-arm crownos-mac-intel crownos-iso crownos-mac)
for profile in crownos-snapdragon crownos-x86; do
    [[ ! -d "$profile/tests" ]] || projects+=("$profile")
done
for project in "${projects[@]}"; do
    (cd "$project" && python3 -m unittest discover -s tests -p 'test_*.py')
done
python3 -m unittest discover -s crownos-mac-installer/macOS/scripts/tests -p test_release_packaging.py
bash migration-assistant/packaging/test-linux.sh
python3 -m unittest discover -s tests -p test_distribution.py
python3 -m unittest discover -s tests -p test_profiles.py
crownos-iso/scripts/packages.sh check
