"""Train the Linux release programs and optimize the final machine code."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / ".build" / "feedback"
LLVM = Path(shutil.which("clang-19") or "/usr/lib/llvm-19/bin/clang").resolve().parent
RUNTIME = "compiler-rt-19.1.7.src"
RUNTIME_HASH = "c12b6e764202c615c1a3af9a13d477846878757ae0e29e5f8979215a6958fffc"
RUNTIME_URL = f"https://github.com/llvm/llvm-project/releases/download/llvmorg-19.1.7/{RUNTIME}.tar.xz"
# QEMU user mode cannot execute AVX-512. Only transfer frontend counts and
# named function order. Branch offsets must always come from the exact ELF.
DONORS = {"x86-64-v4": "x86-64-v3", "znver4": "znver3", "znver5": "znver3"}
OPT = ["-O3", "-flto=thin", "-fno-omit-frame-pointer", "-ffunction-sections",
       "-fdata-sections", "-Wl,--gc-sections", "-fstack-protector-strong",
       "-static", "-Wl,--emit-relocs"]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def output(*command, **options):
    return subprocess.check_output(command, text=True, **options).strip()


def rustlib():
    return Path(output("rustc", "--print", "sysroot")) / "lib/rustlib"


def llvm_lib(arch):
    if arch == "aarch64":
        return Path(os.environ.get("CROWN_ARM64_LLVM_LIB", "/opt/crown-arm64/usr/lib/llvm-19/lib"))
    return LLVM.parent / "lib"


def musl_flags(arch):
    zig = Path(shutil.which(os.environ.get("ZIG", "zig"))).resolve().parent
    headers = zig / "lib/libc/include"
    args = [LLVM / "clang", "-target", arch + "-linux-musl", "-nostdlibinc"]
    for folder in (arch + "-linux-musl", "generic-musl", arch.removesuffix("_64") + "-linux-any", "any-linux-any"):
        args += ["-isystem", headers / folder]
    return args


def runtime(arch, source):
    folder = WORK / arch / "runtime"
    folder.mkdir(parents=True, exist_ok=True)
    profile = source / "lib/profile"
    sources = [*sorted(profile.glob("InstrProfiling*.c")), profile / "InstrProfilingRuntime.cpp"]
    subprocess.run([*musl_flags(arch), "-O2", "-I", source / "lib", "-I", source / "include",
                    "-DCOMPILER_RT_HAS_ATOMICS=1", "-DCOMPILER_RT_HAS_FCNTL_LCK=1",
                    "-DCOMPILER_RT_HAS_UNAME=1", "-fno-exceptions", "-c", *sources],
                   cwd=folder, check=True)
    archive = folder / "profile.a"
    subprocess.run([LLVM / "llvm-ar", "rcs", archive, *(folder / f.with_suffix(".o").name for f in sources)],
                   check=True)
    return archive


def compile_compressor(profile, src, binary, flags):
    arch = profile["arch"]
    lib = rustlib() / (arch + "-unknown-linux-musl") / "lib/self-contained"
    builtins = llvm_lib(arch) / f"clang/19/lib/linux/libclang_rt.builtins-{arch}.a"
    files = sorted(str(f.relative_to(src)) for folder in ("common", "compress", "decompress")
                   for f in (src / "lib" / folder).glob("*.c"))
    if arch == "x86_64":
        files.append("lib/decompress/huf_decompress_amd64.S")
    files += ["programs/" + f + ".c" for f in ("zstdcli", "util", "timefn", "fileio", "fileio_asyncio")]
    subprocess.run([*musl_flags(arch), "-nostdlib", "-fuse-ld=lld", *profile["flags"].split(),
                    "-DZSTD_NOBENCH", "-DZSTD_NODICT", "-DZSTD_NOTRACE", "-DZSTD_LEGACY_SUPPORT=0",
                    "-DZSTD_MULTITHREAD", "-pthread", lib / "crt1.o", lib / "crti.o",
                    *files, *flags, builtins, lib / "libc.a", lib / "crtn.o", "-o", binary],
                   cwd=src, check=True)


def train_compressor(profile, src, archive):
    name = profile["name"]
    folder = WORK / name
    folder.mkdir(parents=True, exist_ok=True)
    if name in DONORS:
        return WORK / DONORS[name] / "zstd.profdata"
    print(f"{name} • Clang PGO training", flush=True)
    instrumented = folder / "zstd-generate"
    compile_compressor(profile, src, instrumented, [
        "-O1", "-static", "-Xclang", "-fprofile-instrument=clang",
        "-Wl,-u,__llvm_profile_runtime", archive])
    command = ["qemu-" + profile["arch"], "-cpu", "max", instrumented]
    corpus = (WORK / "corpus").read_bytes()
    profiles = []
    for action in ("compress", "decompress"):
        raw = folder / f"{action}.profraw"
        raw.unlink(missing_ok=True)
        env = dict(os.environ, LLVM_PROFILE_FILE=str(raw))
        if action == "compress":
            packed = subprocess.check_output([*command, "-T1", "-q", "-3", "-c"], input=corpus, env=env)
        elif subprocess.check_output([*command, "-q", "-d", "-c"], input=packed, env=env) != corpus:
            raise RuntimeError(f"{name} training failed the compression round trip")
        profiles.append(raw)
    merged = folder / "zstd.profdata"
    subprocess.run([LLVM / "llvm-profdata", "merge", *profiles, "-o", merged], check=True)
    return merged


def pgo_compressor(profile, src, archive):
    name = profile["name"]
    merged = train_compressor(profile, src, archive)
    binary = WORK / name / "zstd-use"
    print(f"{name} • building with {merged.parent.name} feedback", flush=True)
    compile_compressor(profile, src, binary, [*OPT, f"-fprofile-instr-use={merged}",
                                              "-Werror=profile-instr-out-of-date",
                                              "-Werror=profile-instr-unprofiled"])
    return binary


def run_bolt(arguments, log):
    with log.open("w") as stream:
        result = subprocess.run([LLVM / "llvm-bolt", *arguments], stdout=stream, stderr=stream)
    report = log.read_text()
    if result.returncode or "enabling relocation mode" not in report:
        raise RuntimeError(f"LLVM BOLT failed. See {log}\n{report[-1800:]}")
    return report


def sample(command, env, counter, destination):
    # BOLT 19 samples static executables from a helper process once per second.
    # Keep the completed program waitable until that helper sees the last counters.
    counter.unlink(missing_ok=True)
    with subprocess.Popen(command, env=env, stdout=subprocess.PIPE) as child:
        status = os.waitid(os.P_PID, child.pid, os.WEXITED | os.WNOWAIT)
        if status.si_status:
            raise RuntimeError(f"Training command failed: {command}")
        time.sleep(1.2)
        child.wait()
        child.communicate(timeout=15)
    if not counter.is_file() or not counter.stat().st_size:
        raise RuntimeError(f"No BOLT counters for {command}")
    counter.replace(destination)


def bolt(binary, arch, prefix, workloads, env, final):
    work = binary.parent
    instrumented = work / "instrumented"
    counter = work / "counters.fdata"
    runtime_file = llvm_lib(arch) / "libbolt_rt_instr.a"
    lib = os.path.relpath(runtime_file, LLVM.parent / "lib")
    run_bolt([binary, "--instrument", "--instrumentation-sleep-time=1",
              "--instrumentation-no-counters-clear", f"--instrumentation-binpath={instrumented}",
              f"--runtime-instrumentation-lib={lib}", f"--instrumentation-file={counter}",
              "-o", instrumented], work / "instrument.log")
    samples = []
    for index, workload in enumerate(workloads):
        path = work / f"run-{index}.fdata"
        sample([*prefix, instrumented, *workload], env, counter, path)
        samples.append(path)
    data = work / "combined.fdata"
    subprocess.run([LLVM / "merge-fdata", *samples, "-o", data], check=True)
    order = work / "functions.txt"
    report = run_bolt([binary, f"--data={data}", "--reorder-blocks=ext-tsp",
                       "--reorder-functions=cdsort", f"--generate-function-order={order}",
                       "--no-huge-pages", "-o", final], work / "optimize.log")
    functions = re.search(r"(\d+) out of \d+ functions .*non-empty execution profile", report)
    layouts = re.search(r"basic block reordering modified layout of (\d+) functions", report)
    if not functions or not int(functions[1]) or not layouts or not int(layouts[1]):
        raise RuntimeError(f"BOLT did not apply the measured profile for {binary}")
    return {"mode": "ext-tsp+cdsort", "profiled_functions": int(functions[1]),
            "reordered_blocks_in_functions": int(layouts[1]), "profile_sha256": digest(data)}


def order_functions(binary, order, final):
    names = {line.split()[-1] for line in output(LLVM / "llvm-nm", "--defined-only", binary).splitlines()
             if line.split()}
    matches = sum(line.split("/")[0] in names for line in order.read_text().splitlines())
    if not matches:
        raise RuntimeError(f"No matching functions from {order} in {binary}")
    run_bolt([binary, "--reorder-functions=user", f"--function-order={order}", "--no-huge-pages",
              "-o", final], binary.parent / "order.log")
    return {"mode": "function-order", "matched_names": matches, "order_sha256": digest(order)}


def finish(final, merged, tool, trained_on, layout):
    info = output(tool, "show", merged)
    hot = re.search(r"Maximum function count: (\d+)", info)
    if not hot or not int(hot[1]):
        raise RuntimeError(f"Empty PGO data in {merged}")
    subprocess.run([LLVM / "llvm-strip", "--strip-all", final], check=True)
    if ".bolt.org.text" not in output("readelf", "-SW", final):
        raise RuntimeError(f"No BOLT text section in {final}")
    record = {"trained_on": trained_on, "pgo_sha256": digest(merged), "max_function_count": int(hot[1]),
              "bolt": layout, "binary_sha256": digest(final)}
    return final, record


def bolt_compressor(profile):
    name, arch = profile["name"], profile["arch"]
    work = WORK / name
    binary = work / "zstd-use"
    final = work / "crown-zstd"
    donor = DONORS.get(name, name)
    print(f"{name} • BOLT", flush=True)
    if name in DONORS:
        layout = order_functions(binary, WORK / donor / "functions.txt", final)
    else:
        packed = work / "corpus.zst"
        unpacked = work / "restored"
        workloads = [["-q", "-f", "-T1", "-3", WORK / "corpus", "-o", packed],
                     ["-q", "-f", "-d", packed, "-o", unpacked]]
        layout = bolt(binary, arch, ["qemu-" + arch, "-cpu", "max"], workloads, os.environ, final)
        if digest(unpacked) != digest(WORK / "corpus"):
            raise RuntimeError(f"Invalid BOLT training round trip for {name}")
    return finish(final, WORK / donor / "zstd.profdata", LLVM / "llvm-profdata", donor, layout)


def rust_build(target, mode, destination, static=False):
    folder = ROOT / "platforms"
    flags = [mode, "-Clink-arg=--emit-relocs"]
    if static:
        flags.append("-Crelocation-model=static")
    env = dict(os.environ, CARGO_ENCODED_RUSTFLAGS="\x1f".join(flags), CARGO_PROFILE_RELEASE_STRIP="none")
    subprocess.run(["cargo", "build", "--locked", "--release", "--target", target, "--target-dir",
                    folder / "target", "--config", f"target.{target}.linker='rust-lld'"],
                   env=env, cwd=folder, check=True)
    shutil.copy(folder / "target" / target / "release/crown-migrate", destination)


def assistant(arch, payload):
    target = arch + "-unknown-linux-musl"
    host = output("rustc", "-vV").split("host: ")[1].splitlines()[0]
    profdata = rustlib() / host / "bin/llvm-profdata"
    folder = WORK / arch
    folder.mkdir(exist_ok=True, parents=True)
    compiled, merged = folder / "migrate-use", folder / "migrate.profdata"
    final = folder / "crown-migrate"
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        stage = Path(temp)
        shutil.copytree(payload, stage / "profile")
        executable = stage / "generate"
        system = stage / "fixture"
        compatible = system / "sys/firmware/devicetree/base/compatible"
        compatible.parent.mkdir(parents=True)
        compatible.write_bytes(b"apple,j274\0apple,t8103\0")
        prefix = [] if arch == "x86_64" else ["qemu-aarch64", "-cpu", "max", "-L", system]
        env = dict(os.environ, XDG_CONFIG_HOME=str(stage / "config"), HOME=str(stage))
        env.pop("LLVM_PROFILE_FILE", None)
        workloads = [["plan", "--defaults"], ["apply", "--defaults"], ["rollback"]]
        print(f"{arch} • Rust PGO training", flush=True)
        rust_build(target, f"-Cprofile-generate={stage}/raw", executable)
        for workload in workloads:
            subprocess.run([*prefix, executable, *workload], env=env, check=True, stdout=subprocess.DEVNULL)
        subprocess.run([profdata, "merge", stage / "raw", "-o", merged], check=True)
        use = f"-Cprofile-use={merged}"
        # BOLT 19 cannot instrument the self-relocating musl PIE startup on x86.
        # Train a fixed-address twin and transfer function names to the PIE.
        pie = arch == "x86_64"
        rust_build(target, use, compiled, static=pie)
        training_binary = stage / "migrate-use"
        shutil.copy(compiled, training_binary)
        layout = bolt(training_binary, arch, prefix, workloads, env, final)
        if pie:
            rust_build(target, use, compiled)
            layout = order_functions(compiled, stage / "functions.txt", final)
            if not re.search(r"Type:\s+DYN", output("readelf", "-h", final)):
                raise RuntimeError("The x86-64 assistant lost PIE")
        shutil.copy(final, executable)
        for workload in workloads:
            subprocess.run([*prefix, executable, *workload], env=env, check=True, stdout=subprocess.DEVNULL)
    return finish(final, merged, profdata, arch, layout)
