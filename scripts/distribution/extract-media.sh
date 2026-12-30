#!/usr/bin/env bash
# Extract only the files that the signed migration handoff can name.
set -euo pipefail
shopt -s nullglob
images=(media/*.iso)
[[ ${#images[@]} == 1 ]] || { echo "Expected one ISO" >&2; exit 1; }
image=$PWD/${images[0]}
mkdir -p media/payload
case "$CROWNOS_PLATFORM" in
    x86_64)
        bsdtar -C media/payload -xf "$image" 'crownos/boot/x86_64/vmlinuz-linux*' \
            'crownos/boot/x86_64/initramfs-linux*.img' crownos/x86_64/airootfs.sfs
        ;;
    arm64|snapdragon)
        bsdtar -C media/payload -xf "$image" crownos/boot/aarch64/crownos.efi \
            crownos/aarch64/airootfs.sfs crownos/aarch64/models crownos/aarch64/windows-models
        jq -e --rawfile hardware media/payload/crownos/aarch64/models \
            'length > 0 and all(.[]; . as $model | ($hardware | split("\n") | index($model)) != null)' <<<"$MODELS"
        ;;
    mac-intel)
        jq -e --rawfile hardware crownos-iso/target/mac-intel/profile/airootfs/usr/lib/crownos/models \
            'length > 0 and all(.[]; . as $model | ($hardware | split("\n") | index($model)) != null)' <<<"$MODELS"
        ;;
    *) exit 1 ;;
esac
