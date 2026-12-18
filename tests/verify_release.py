"""Verify the full distribution on an x86-64 Linux runner with QEMU user mode."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import tomllib

ROOT = Path(__file__).resolve().parents[1]
TARGETS = {"x86-64", "x86-64-v2", "x86-64-v3", "x86-64-v4", "mac-arm64",
           "snapdragon-arm64", "snapdragon-x"}
TARGETS.update(f"znver{i}" for i in range(1, 6))
TARGETS.update(f"mac-m{i}" for i in range(1, 5))


def run(*args, **kwargs):
    return subprocess.run(args, check=True, stdout=subprocess.PIPE, **kwargs).stdout


def check_config(profile, metadata):
    cargo = tomllib.loads((profile / "cargo.toml").read_text())
    triple = metadata["arch"] + "-unknown-linux-gnu"
    assert "-Ctarget-cpu=" + metadata["rust_cpu"] in cargo["target"][triple]["rustflags"]
    assert cargo["profile"]["release"]["lto"] == "thin"
    flags = run("rustc", "--print", "cfg", "--target", triple,
                "-Ctarget-cpu=" + metadata["rust_cpu"], stderr=subprocess.STDOUT)
    assert b"not a recognized" not in flags
    config = (profile / "makepkg.conf").read_text()
    assert metadata["flags"] in config and "-flto=thin" in config
    # Supply a fixture instead of sourcing the runner's makepkg configuration.
    fixture = config[config.index("[[ $CARCH"):]
    result = run("bash", "-ec", fixture + '\nprintf "%s" "$CFLAGS"',
                 env={**os.environ, "CARCH": metadata["arch"], "CFLAGS": "-march=native -O2 -fPIC"})
    with tempfile.TemporaryDirectory() as workspace:
        env = dict(os.environ, CARCH=metadata["arch"], CROWN_PGO_GENERATE=workspace)
        generate = run("bash", "-ec", fixture + '\nprintf "%s" "$CFLAGS" "$LDFLAGS"', env=env)
        assert b"-fprofile-instr-generate=" in generate
        invalid = dict(env, CROWN_PGO_USE=workspace + "/missing")
        assert subprocess.run(["bash", "-ec", fixture], env=invalid, capture_output=True).returncode
        recorded = Path(workspace) / "sample.profdata"
        recorded.write_bytes(b"flag check")
        env.pop("CROWN_PGO_GENERATE")
        env.update(CROWN_PGO_USE=str(recorded), CROWN_BOLT="1")
        use = run("bash", "-ec", fixture + '\nprintf "%s" "$CFLAGS" "$LDFLAGS" "${OPTIONS[@]}"', env=env)
        assert b"-fprofile-instr-use=" in use and b"--emit-relocs" in use and b"!strip" in use
    cflags = result.decode().split()
    assert "-fPIC" in cflags and "-march=native" not in cflags and "-O3" in cflags
    run("clang", "-target", triple, *cflags, "-Werror", "-xc", "-c", "-", "-o", os.devnull,
        input=b"int main(void) { return 0; }")
    packages = (profile / "desktop.list").read_text().splitlines()
    assert "refind" not in packages and "wayland" in packages
    if metadata["arch"] == "aarch64":
        assert metadata["device_tree"] and "vulkan-intel" not in packages
    defaults = ROOT / "crownos-iso/defaults"
    assert sorted(f.name for f in defaults.glob("*.ron")) == sorted(f.name for f in (profile / "defaults").iterdir())
    for original in defaults.glob("*.ron"):
        assert original.read_bytes() == (profile / "defaults" / original.name).read_bytes()


def simulated_hardware(root, name, arm):
    if arm:
        devices = {
            "mac-arm64": "apple,t8103", "mac-m1": "apple,t8103", "mac-m2": "apple,t8112",
            "mac-m3": "apple,t8122", "mac-m4": "apple,t8132",
            "snapdragon-arm64": "qcom,sc8280xp", "snapdragon-x": "qcom,x1e80100",
        }
        compatible = root / "sys/firmware/devicetree/base/compatible"
        compatible.parent.mkdir(parents=True)
        compatible.write_bytes(b"vendor,board\0" + devices[name].encode() + b"\0")
        return
    family, model = {"znver1": (23, 1), "znver2": (23, 49), "znver3": (25, 1),
                     "znver4": (25, 97), "znver5": (26, 68)}.get(name, (25, 1))
    (root / "proc").mkdir(parents=True)
    (root / "proc/cpuinfo").write_text(
        f"vendor_id: AuthenticAMD\ncpu family: {family}\nmodel: {model}\n"
        "flags: cx16 lahf_lm popcnt pni ssse3 sse4_1 sse4_2 avx avx2 bmi1 bmi2 f16c fma "
        "movbe xsave abm aes pclmulqdq sha_ni adx rdseed sse4a clwb rdpid vaes vpclmulqdq "
        "avx512f avx512bw avx512cd avx512dq avx512vl avx512_bf16 avx512_vnni avx512vbmi "
        "avx512_vp2intersect avx_vnni\n")


def check_migration(assistant, home, name, arm):
    env = dict(os.environ, HOME=str(home), XDG_CONFIG_HOME=str(home / "config dir"))
    config = home / "config dir/crownos"
    command = ["qemu-aarch64", "-cpu", "max", assistant] if arm else [assistant]
    plan = run(*command, "plan", "--defaults", env=env, stderr=subprocess.PIPE)
    assert not home.exists()
    native = not arm and b"Hardware match: true" in plan
    if not native:
        result = subprocess.run([*command, "apply"], env=env, capture_output=True)
        assert result.returncode == 1 and not home.exists(), result
        assert name != "x86-64"
        fixture = home.parent / "hardware"
        simulated_hardware(fixture, name, arm)
        emulator = "qemu-aarch64" if arm else "qemu-x86_64"
        command = [emulator, "-L", fixture, "-cpu", "max", assistant]
        assert b"Hardware match: true" in run(*command, "plan", env=env)
    config.mkdir(parents=True)
    existing = config / "dock.ron"
    existing.write_text("personal settings")
    (config / "input.ron").symlink_to("missing")
    run(*command, "apply", env=env)
    assert not (config / "appearance.ron").exists()
    for _ in range(2):
        run(*command, "apply", "--defaults", env=env)
    installed = config / "profiles" / name
    assert (config / "appearance.ron").is_symlink()
    assert os.access(installed / "crown-zstd", os.X_OK)
    local = installed / "makepkg.conf"
    original = local.read_bytes()
    local.write_text("preserve changes")
    for action in ("rollback", "apply"):
        result = subprocess.run([*command, action], env=env, capture_output=True)
        assert result.returncode == 1 and local.read_text() == "preserve changes"
    local.write_bytes(original)
    run(*command, "rollback", env=env)
    run(*command, "rollback", env=env)
    assert existing.read_text() == "personal settings"
    assert (config / "input.ron").is_symlink()
    assert not (config / "appearance.ron").is_symlink() and not installed.exists()
    return native


def check_feedback(folder, metadata):
    reports = json.loads((folder / "optimization.json").read_text())
    assert set(reports) == {"crown-zstd", "crown-migrate"}
    name = metadata["name"]
    transfers = {"x86-64-v4": "x86-64-v3", "znver4": "znver3", "znver5": "znver3"}
    for program, record in reports.items():
        assistant = program == "crown-migrate"
        executable = folder / program if assistant else folder / "profile" / program
        assert hashlib.sha256(executable.read_bytes()).hexdigest() == record["binary_sha256"]
        assert record["max_function_count"] > 0
        assert len(bytes.fromhex(record["pgo_sha256"])) == 32
        expected = metadata["arch"] if assistant else transfers.get(name, name)
        assert record["trained_on"] == expected
        sections = run("readelf", "-SW", executable)
        assert b".bolt.org.text" in sections
        assert b"__llvm_prf" not in sections and b".bolt.instr" not in sections
        layout = record["bolt"]
        if (assistant and expected == "x86_64") or (not assistant and name in transfers):
            assert layout["mode"] == "function-order"
            assert layout["matched_names"] > 0 and len(bytes.fromhex(layout["order_sha256"])) == 32
        else:
            assert layout["mode"] == "ext-tsp+cdsort"
            assert layout["profiled_functions"] >= layout["reordered_blocks_in_functions"] > 0
            assert len(bytes.fromhex(layout["profile_sha256"])) == 32
        if assistant and expected == "x86_64":
            assert int.from_bytes(executable.read_bytes()[16:18], "little") == 3  # ET_DYN


def verify(dist):
    run("sha256sum", "--check", "SHA256SUMS", cwd=dist)
    expected = {f"crownos-{name}.tar.xz" for name in TARGETS}
    assert {f.name for f in dist.glob("*.tar.xz")} == expected
    assert {line.split()[1] for line in (dist / "SHA256SUMS").read_text().splitlines()} == expected
    for name in sorted(TARGETS):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            folder = root / f"crownos-{name}"
            with tarfile.open(dist / (folder.name + ".tar.xz")) as archive:
                archive.extractall(root, filter="data")
            profile = folder / "profile"
            metadata = json.loads((profile / "profile.json").read_text())
            assert metadata["name"] == name
            arm = name.startswith(("mac-", "snapdragon-"))
            assert metadata["arch"] == ("aarch64" if arm else "x86_64")
            assistant = folder / "crown-migrate"
            zstd = profile / "crown-zstd"
            for program in (assistant, zstd):
                elf = program.read_bytes()[:20]
                assert elf[:6] == b"\x7fELF\x02\x01"
                assert int.from_bytes(elf[18:20], "little") == (183 if arm else 62)
                assert b"INTERP" not in run("readelf", "-l", program)
            check_feedback(folder, metadata)
            check_config(profile, metadata)
            native = check_migration(assistant, root / "test-home", name, arm)
            if not native and name in ("x86-64-v4", "znver4", "znver5"):
                print(name, "verified, compressor execution skipped (requires AVX-512)")
                continue
            emulator = "qemu-aarch64" if arm else "qemu-x86_64"
            command = [zstd] if native else [emulator, "-cpu", "max", zstd]
            data = bytes(range(256)) * 1024
            packed = run(*command, "-T1", "-q", "-c", "-", input=data)
            assert run("zstd", "-dc", input=packed) == data
            assert run(*command, "-q", "-dc", input=packed) == data
            print(name, "verified with compression round trip")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run with Python assertions enabled")
    verify(Path(sys.argv[1]).resolve())
