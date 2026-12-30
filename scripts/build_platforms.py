#!/usr/bin/env python3
"""Build the CrownOS distribution from sibling checkouts."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile
import tomllib
import urllib.request

import profile_build as train

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / ".build"
ZIG = os.environ.get("ZIG", "zig")
ZIG_VERSION = "0.15.2"
ZSTD = "1.5.7"
SOURCE = f"https://codeload.github.com/facebook/zstd/tar.gz/refs/tags/v{ZSTD}"
DIGEST = "37d7284556b20954e56e1ca85b80226768902e2edabd3b649e9e72c0c9012ee3"
IMAGE_PLATFORM = {"x86": "x86_64", "mac": "apple-silicon", "snapdragon": "snapdragon"}
PLATFORMS = tuple(IMAGE_PLATFORM)


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def profiles():
    result = {}
    for platform in PLATFORMS:
        repo = ROOT / f"crownos-{platform}"
        if not (repo / "platform.toml").is_file():
            repo = ROOT.parent / repo.name
        meta = tomllib.loads((repo / "platform.toml").read_text())
        cpus = meta.pop("profiles")
        if cpus.get(meta["baseline"]) != "baseline":
            raise ValueError(f"Missing baseline for {platform}")
        for name, cpu in cpus.items():
            if name in result or not re.fullmatch("[a-z0-9-]+", name):
                raise ValueError(f"Invalid or duplicate profile {name}")
            profile = dict(meta, name=name, cpu=cpu, repo=repo, platform=platform)
            profile["flags"] = cpu_flags(profile)[0]
            result[name] = profile
    return result


def sources(name, extension, url, checksum):
    archive = CACHE / (name + extension)
    if not archive.exists():
        with urllib.request.urlopen(url, timeout=90) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != checksum:
            raise ValueError(f"Checksum mismatch for {name}")
        archive.write_bytes(data)
    if sha256(archive) != checksum:
        raise ValueError(f"Checksum mismatch for {archive}")
    with tarfile.open(archive) as source:
        source.extractall(CACHE / "sources", filter="data")
    return CACHE / "sources" / name


def cpu_flags(profile):
    if profile["cpu"] == "baseline":
        rust = "x86-64" if profile["arch"] == "x86_64" else "generic"
        return profile["baseline_flags"], rust
    cpu = profile["cpu"].replace("_", "-")
    if profile["arch"] == "aarch64":
        return f"-mcpu={cpu}", cpu
    tune = cpu if cpu.startswith("znver") else "generic"
    return f"-march={cpu} -mtune={tune}", cpu


def package_list(path):
    return [row.strip() for row in path.read_text().splitlines()
            if row.strip() and not row.lstrip().startswith("#")]


def output_version(tool):
    return subprocess.check_output([tool, "--version"], text=True).splitlines()[0]


def configure(profile, output):
    iso = ROOT / "crownos-iso"
    config = profile["repo"] / "config"
    flags, rust = cpu_flags(profile)
    with tempfile.TemporaryDirectory() as temp:
        staging = Path(temp)
        shutil.copytree(ROOT / "config", staging / "config")
        subprocess.run(["git", "apply", "--whitespace=error", config / "build.patch"],
                       cwd=staging / "config", check=True)
        for template in (staging / "config").glob("*.in"):
            text = (template.read_text().replace("@CPU_FLAGS@", flags)
                    .replace("@RUST_CPU@", rust).replace("@ARCH@", profile["arch"]))
            if re.search("@[A-Z_]+@", text):
                raise ValueError(f"Unresolved placeholder in {template}")
            (output / template.stem).write_text(text)
    tomllib.loads((output / "cargo.toml").read_text())
    subprocess.run(["bash", "-n", output / "makepkg.conf"], check=True)
    excluded = set(package_list(config / "exclude-packages.list"))
    platform = IMAGE_PLATFORM[profile["platform"]]
    packages = package_list(iso / "packages" / "desktop.list")
    platform_lists = iso / "packages" / "platforms"
    if platform_lists.is_dir():
        packages += package_list(platform_lists / platform / "platform.list")
    (output / "desktop.list").write_text("".join(
        f"{pkg}\n" for pkg in dict.fromkeys(packages) if pkg not in excluded))
    defaults = output / "defaults"
    defaults.mkdir()
    for path in sorted((iso / "defaults").glob("*.ron")):
        shutil.copyfile(path, defaults / path.name)
    if not any(defaults.iterdir()):
        raise ValueError("Missing CrownOS settings. Initialize the crownos-iso submodule.")
    details = {key: profile[key] for key in ("name", "arch", "platform", "label", "baseline")}
    details.update(flags=flags, rust_cpu=rust, zstd=ZSTD, zig=ZIG_VERSION,
                   compressor_cpu=profile["cpu"], compiler_flags=train.OPT,
                   compiler="Clang 19", rustc=output_version("rustc"))
    if profile["arch"] == "aarch64":
        details["device_tree"] = profile["device_tree"][profile["name"]]
        if not details["device_tree"]:
            raise ValueError("ARM profiles need a device-tree match")
    (output / "profile.json").write_text(json.dumps(details, indent=2) + "\n")


def notices(directory, src, runtime):
    directory.mkdir()
    for license_name in ("LICENSE-APACHE", "LICENSE-MIT"):
        shutil.copyfile(ROOT / license_name, directory / license_name)
    shutil.copyfile(src / "LICENSE", directory / "Zstandard")
    shutil.copyfile(runtime / "LICENSE.TXT", directory / "LLVM")
    zig = Path(shutil.which(ZIG)).resolve().parent
    shutil.copyfile(zig / "LICENSE", directory / "Zig")
    shutil.copyfile(zig / "lib/libc/musl/COPYRIGHT", directory / "musl")
    crates = subprocess.check_output(["cargo", "metadata", "--locked", "--format-version", "1"],
                                     cwd=ROOT / "platforms")
    for package in json.loads(crates)["packages"]:
        if package["source"]:
            folder = Path(package["manifest_path"]).parent
            for path in folder.glob("LICENSE*"):
                if path.is_file():
                    shutil.copyfile(path, directory / (package["name"] + "-" + path.name))


def pack(folder, path):
    with tarfile.open(path, "w:xz", preset=3) as archive:
        for item in sorted(folder.rglob("*")):
            if item.is_file():
                info = tarfile.TarInfo(str(item.relative_to(folder.parent)))
                info.mode = 0o755 if item.name in ("crown-migrate", "crown-zstd") else 0o644
                info.size = item.stat().st_size
                with item.open("rb") as stream:
                    archive.addfile(info, stream)


def compressors(selected, choices, src, runtime, jobs):
    train.WORK.mkdir(parents=True, exist_ok=True)
    corpus = b"".join(path.read_bytes() for path in sorted((src / "lib").rglob("*.c")))
    (train.WORK / "corpus").write_bytes(corpus)
    runtimes = {arch: train.runtime(arch, runtime) for arch in {p["arch"] for p in selected}}
    trainers = {train.DONORS.get(p["name"], p["name"]) for p in selected}
    transfers = [p["name"] for p in selected if p["name"] in train.DONORS]

    def compile_one(name):
        profile = choices[name]
        train.pgo_compressor(profile, src, runtimes[profile["arch"]])
        return name, train.bolt_compressor(profile)

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        results = dict(pool.map(compile_one, sorted(trainers)))
        results.update(pool.map(compile_one, transfers))
    return results


def assistants(selected, choices, binaries):
    results = {}
    for arch in sorted({p["arch"] for p in selected}):
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Path(tmp)
            baseline = "x86-64" if arch == "x86_64" else "mac-arm64"
            configure(choices[baseline], fixture)
            example = next(p["name"] for p in selected if p["arch"] == arch)
            shutil.copyfile(binaries[example][0], fixture / "crown-zstd")
            results[arch] = train.assistant(arch, fixture)
    return results


def build(selected, choices, destination, jobs):
    if subprocess.check_output([ZIG, "version"], text=True).strip() != ZIG_VERSION:
        raise ValueError(f"Use Zig {ZIG_VERSION}")
    if not (ROOT / "crownos-iso/packages/desktop.list").is_file():
        raise ValueError("Run git submodule update --init -- crownos-iso")
    if destination.exists() and any(destination.iterdir()):
        raise ValueError(f"Use an empty output directory to prevent stale assets: {destination}")
    CACHE.mkdir(exist_ok=True)
    src = sources(f"zstd-{ZSTD}", ".tar.gz", SOURCE, DIGEST)
    runtime = sources(train.RUNTIME, ".tar.xz", train.RUNTIME_URL, train.RUNTIME_HASH)
    binaries = compressors(selected, choices, src, runtime, jobs)
    migration = assistants(selected, choices, binaries)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        output = Path(temp) / "archives"
        output.mkdir()
        licenses = Path(temp) / "licenses"
        notices(licenses, src, runtime)
        for profile in selected:
            folder = Path(temp) / ("crownos-" + profile["name"])
            payload = folder / "profile"
            payload.mkdir(parents=True)
            configure(profile, payload)
            compressor, compressor_stats = binaries[profile["name"]]
            assistant, assistant_stats = migration[profile["arch"]]
            shutil.copyfile(compressor, payload / "crown-zstd")
            shutil.copyfile(assistant, folder / "crown-migrate")
            stats = {"crown-zstd": compressor_stats, "crown-migrate": assistant_stats}
            (folder / "optimization.json").write_text(json.dumps(stats, indent=2) + "\n")
            shutil.copyfile(ROOT / "platforms/README.md", folder / "README.md")
            shutil.copytree(licenses, folder / "licenses")
            pack(folder, output / (folder.name + ".tar.xz"))
            print(f"Packed {folder.name}", flush=True)
        (output / "SHA256SUMS").write_text("".join(
            f"{sha256(path)}  {path.name}\n" for path in sorted(output.glob("*.tar.xz"))))
        output.replace(destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="show all profile names")
    parser.add_argument("--jobs", type=int, default=3, help="parallel compressor builds")
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    parser.add_argument("targets", nargs="*", help="profile names, default all")
    args = parser.parse_args()
    choices = profiles()
    if args.list:
        for name, profile in choices.items():
            print(name, profile["label"], cpu_flags(profile)[0], sep="\t")
        return
    for name in args.targets:
        if name not in choices:
            parser.error(f"unknown target {name}")
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    selected = [choices[name] for name in dict.fromkeys(args.targets or choices)]
    build(selected, choices, args.output.resolve(), args.jobs)


if __name__ == "__main__":
    main()
