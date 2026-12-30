#!/usr/bin/env bash
# The ISO and package set must come from the same successful release run.
set -euo pipefail
tag=v$VERSION
repo=Crown-OS/crownos-iso
sha=$(git -C crownos-iso rev-parse HEAD)
[[ $IMAGE_RUN =~ ^[0-9]+$ ]]
gh api "repos/$repo/actions/runs/$IMAGE_RUN" | jq -e --arg tag "$tag" --arg sha "$sha" --arg repo "$repo" '
    .conclusion == "success" and .event == "push" and .head_repository.full_name == $repo
    and .head_branch == $tag and .head_sha == $sha and .path == ".github/workflows/release.yml"'
gh run download "$IMAGE_RUN" --repo "$repo" --name iso --dir media
gh run download "$IMAGE_RUN" --repo "$repo" --name repo --dir packages
gh release download "$tag" --repo "$repo" --pattern SHA256SUMS --pattern '*.iso.sig' --dir media
printf '%s\n' "${CROWNOS_ISO_PUBLIC_KEY:?Set the armored release signing public key}" | gpg --dearmor >iso.gpg
images=(media/*.iso)
[[ ${#images[@]} == 1 ]]
gpgv --keyring "$PWD/iso.gpg" "${images[0]}.sig" "${images[0]}"
(cd media && sha256sum --strict --check SHA256SUMS)
gh release view "repo-$tag" --repo "$repo" --json assets --jq \
    '.assets[] | select(.name | endswith(".pkg.tar.zst")) | [.digest, .name] | @tsv' \
    | sed -e 's/^sha256://' -e $'s/\t/  /' | LC_ALL=C sort >published.sha256
(cd packages && sha256sum -- *.pkg.tar.zst) | LC_ALL=C sort | diff -u published.sha256 -
