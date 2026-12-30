#!/usr/bin/env bash
# Usage: add.sh REPOSITORY [DIRECTORY]
# Adds Crown-OS/REPOSITORY as a submodule at DIRECTORY, which defaults to
# REPOSITORY. Use DIRECTORY when the path dependencies name another directory.

# shellcheck source=scripts/lib.sh
source "$(dirname -- "${BASH_SOURCE[0]}")/lib.sh"

repository=${1:?add needs a Crown-OS repository name}
directory=${2:-$repository}
url="https://github.com/Crown-OS/$repository.git"
if is_initialized "$directory" && ! git -C "$directory" rev-parse --verify --quiet HEAD >/dev/null; then
    # A new local component can satisfy sibling paths before its first commit.
    # Git cannot create the gitlink until that commit exists.
    [[ $(git -C "$directory" remote get-url origin) == "$url" ]] || die "check the origin of $directory"
    git config --file .gitmodules "submodule.$directory.path" "$directory"
    git config --file .gitmodules "submodule.$directory.url" "$url"
    git config --file .gitmodules "submodule.$directory.branch" main
    git config --file .gitmodules "submodule.$directory.ignore" all
    echo "registered $directory locally; repeat just add $repository $directory after the first component commit"
    exit 0
fi
git submodule add --quiet --branch main "$url" "$directory"
git config --file .gitmodules "submodule.$directory.ignore" all
git add .gitmodules
echo "added $directory; commit .gitmodules and $directory"
