"""Resolve the build inputs once. Every runner then uses the same revisions."""
import concurrent.futures
import json
import os
from pathlib import Path
import re
import subprocess
import sys

PC = ("x86_64", "arm64", "snapdragon")
MAC = ("mac-intel", "apple-silicon")
ASSISTANT = ("migration-assistant", "crownos-install-common", "crownui", "crownos-config",
             "crownos-ipc", "crownos-protocols", "crownos-voice")
MEDIA = ("crownos-icon-theme", "crownos-config", "crownos-plugins")
SOURCES = Path("sources.json")


def repositories(platform):
    if platform not in (*PC, *MAC):
        raise ValueError("Unknown distribution platform")
    media = {
        "x86_64": (), "apple-silicon": (), "mac-intel": (*MEDIA, "crownos-mac-intel"),
        "arm64": (*MEDIA, "crownos-arm"),
        "snapdragon": (*MEDIA, "crownos-arm", "crownos-snapdragon"),
    }
    return {"assistant": ASSISTANT if platform in PC else (),
            "media": ("crownos-iso", *media[platform]), "assemble": ("crownos-iso",)}


def run(*args):
    return subprocess.check_output(args, text=True).strip()


def resolve(platform, version):
    if not re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", version):
        raise ValueError("Specify a numeric version X.Y.Z")
    names = sorted({repo for group in repositories(platform).values() for repo in group})

    def revision(name):
        ref = f"v{version}" if name == "crownos-iso" else "main"
        return run("gh", "api", f"repos/Crown-OS/{name}/commits/{ref}", "--jq", ".sha")

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        sources = dict(zip(names, pool.map(revision, names)))
    document = {"version": version, "platform": platform, "sources": sources,
                "workspace": run("git", "rev-parse", "HEAD")}
    SOURCES.write_text(json.dumps(document, indent=2) + "\n")


def checkout(platform, version, group):
    document = json.loads(SOURCES.read_text())
    if (document["platform"] != platform or document["version"] != version
            or document["workspace"] != run("git", "rev-parse", "HEAD")):
        raise ValueError("Source list does not belong to this build")
    for name in repositories(platform)[group]:
        sha = document["sources"][name]
        if not re.fullmatch("[a-f0-9]{40}", sha):
            raise ValueError("Expected a full commit identifier")
        run("git", "init", "-q", name)
        run("git", "-C", name, "remote", "add", "origin", f"https://github.com/Crown-OS/{name}.git")
        run("git", "-C", name, "fetch", "--quiet", "--no-tags", "--depth=1", "origin", sha)
        run("git", "-C", name, "checkout", "--quiet", "--detach", sha)
        if name == "crownos-iso":
            run("git", "-C", name, "fetch", "--quiet", "--depth=1", "origin", "refs/tags/v*:refs/tags/v*")
            tag = run("git", "-C", name, "rev-parse", f"refs/tags/v{version}^{{commit}}")
            if tag != sha:
                raise ValueError("Release tag changed after source resolution")


if __name__ == "__main__":
    target, release = os.environ["CROWNOS_PLATFORM"], os.environ["VERSION"]
    if sys.argv[1] == "resolve":
        resolve(target, release)
    else:
        checkout(target, release, sys.argv[1])
