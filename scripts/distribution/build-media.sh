#!/usr/bin/env bash
# Run only inside the disposable Arch build container.
set -euo pipefail

case "$CROWNOS_PLATFORM:$(uname -m)" in
    arm64:aarch64|snapdragon:aarch64)
        packages=(mtools dosfstools libisoburn squashfs-tools)
        ;;
    mac-intel:x86_64) packages=(archiso dosfstools libisoburn squashfs-tools rust) ;;
    *) echo "Wrong native architecture for $CROWNOS_PLATFORM" >&2; exit 1 ;;
esac

pacman-key --init
pacman-key --populate
pacman -Syu --needed --noconfirm base-devel git github-cli go libdrm neovim yazi jq libarchive \
    python pacman-contrib gtk-update-icon-cache sudo "${packages[@]}"
id builder >/dev/null 2>&1 || useradd --create-home -K SUB_UID_MIN=100000 -K SUB_GID_MIN=100000 builder
if [[ "$CROWNOS_PLATFORM" != mac-intel ]]; then
    for mappings in /etc/subuid /etc/subgid; do
        grep -q '^builder:' "$mappings" || { echo "Missing builder range in $mappings" >&2; exit 1; }
    done
fi
echo 'builder ALL=(ALL) NOPASSWD: ALL' > /etc/sudoers.d/crown-media
runuser -u builder -- bash -c 'printf "%s\n" "PKGEXT=.pkg.tar.zst" > "$HOME/.makepkg.conf"'
chown -R builder crownos-iso
export GITHUB_REF_NAME="v$VERSION" GITHUB_REF_TYPE=tag GITHUB_REPOSITORY=Crown-OS/crownos-iso
as_builder() {
    sudo -H -u builder --preserve-env=CROWNOS_PLATFORM,GH_TOKEN,GITHUB_REF_NAME,GITHUB_REF_TYPE,GITHUB_REPOSITORY -- "$@"
}
cd crownos-iso
selection=()
if [[ $RELEASE_STATUS == preview ]]; then selection+=(--include-candidates); fi
as_builder scripts/gate.sh
as_builder scripts/manifest.sh resolve target/repo --icon-theme "$PWD/../crownos-icon-theme" --siblings "$PWD/.."
if [[ "$CROWNOS_PLATFORM" == mac-intel ]]; then
    as_builder scripts/build-mac-intel.sh --repo "$PWD/target/repo" "${selection[@]}"
else
    as_builder scripts/build-arm-image.sh --repo "$PWD/target/repo" --channel stable "${selection[@]}"
fi
