#!/usr/bin/env bash
# One notarization run produces two packages. Select only the matching Mac package.
set -euo pipefail
case "$CROWNOS_PLATFORM" in
    apple-silicon)
        name="crownos-apple-silicon-$VERSION.json"
        gh release download "v$VERSION" --repo Crown-OS/crownos-mac --dir media \
            --pattern "$name" --pattern SHA256SUMS --pattern release-lock.json
        (
            cd media
            for file in "$name" release-lock.json; do
                awk -v file="$file" '$2 == file { print }' SHA256SUMS | sha256sum --strict --check
            done
        )
        mv media/release-lock.json release-lock.json
        iso=$(jq -er '.sources["crownos-iso"] | select(test("^[a-f0-9]{40}$"))' sources.json)
        jq -e --arg version "$VERSION" --arg iso "$iso" --argjson targets "$MODELS" '
            .schema_version == 1 and .version == $version and .packages.iso_commit == $iso and
            ($targets | length > 0) and
            ($targets - (.models | keys) | length == 0)' release-lock.json
        ;;
    mac-intel) ;;
    *) exit 1 ;;
esac
[[ "$APP_RUN" =~ ^[0-9]+$ ]]
repo=Crown-OS/crownos-mac-installer
sha=$(gh api "repos/$repo/actions/runs/$APP_RUN" | jq -er --arg repo "$repo" '
    select(.conclusion == "success" and .head_repository.full_name == $repo and
    .path == ".github/workflows/release-app.yml" and
    ((.event == "push" and (.head_branch | startswith("v"))) or
     (.event == "workflow_dispatch" and .head_branch == "main"))) | .head_sha')
gh run download "$APP_RUN" --repo "$repo" --name crownos-mac-installers --dir signed
(cd signed && sha256sum --strict --check SHA256SUMS)
app=$(jq -er --arg sha "$sha" --arg run "$APP_RUN" --arg key "$CROWNOS_CATALOG_PUBLIC_KEY" '
    select(.commit == $sha and .run_id == $run and .catalog_public_key == $key and
           .install_ffi_version == "0.1.0") | .version' signed/build.json)
[[ "$app" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]
if [[ "$CROWNOS_PLATFORM" == apple-silicon ]]; then
    jq -e --arg app "$app" '
        def components: split(".") | map(tonumber);
        (.minimum_installer | test("^[0-9]+[.][0-9]+[.][0-9]+$")) and
        (($app | components) >= (.minimum_installer | components))' release-lock.json
fi
mkdir -p native
cp "signed/CrownOS-Installer-$app-$CROWNOS_PLATFORM.pkg" native/migration-macos.pkg
cp signed/build.json media/mac-build.txt
