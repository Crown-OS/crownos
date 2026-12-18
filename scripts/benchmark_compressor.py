#!/usr/bin/env python3
"""Compare a native CrownOS compressor with a control from the same build tree."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import tempfile
import time

import build_platforms as build
import profile_build as train


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def measure(binaries, source, packed, runs):
    def execute(binary, arguments, output=subprocess.DEVNULL):
        start = time.monotonic_ns()
        subprocess.run([binary, *arguments], check=True, stdout=output)
        return (time.monotonic_ns() - start) / 1e6

    compress = ["-q", "-T1", "-3", "-c", source]
    decompress = ["-q", "-d", "-c", packed]
    restored = packed.with_suffix(".tar")
    result = {"input_bytes": source.stat().st_size, "input_sha256": checksum(source),
              "optimized_sha256": train.digest(binaries["pgo_bolt"]),
              "control_sha256": train.digest(binaries["control"])}
    for binary in binaries.values():
        with packed.open("wb") as stream:
            execute(binary, compress, stream)
        with restored.open("wb") as stream:
            execute(binary, decompress, stream)
        if checksum(restored) != result["input_sha256"]:
            raise RuntimeError(f"Compression round trip failed for {binary}")

    for action, arguments in (("compress", compress), ("decompress", decompress)):
        values = {name: [] for name in binaries}
        for iteration in range(runs + 2):
            order = reversed(binaries) if iteration % 2 else binaries
            for name in order:
                elapsed = execute(binaries[name], arguments)
                if iteration >= 2:
                    values[name].append(elapsed)
        medians = {name: statistics.median(times) for name, times in values.items()}
        result[action] = {"median_ms": medians, "all_ms": values}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    choices = build.profiles()
    parser.add_argument("profile", choices=choices)
    parser.add_argument("input", type=Path)
    parser.add_argument("--runs", type=int, default=16)
    args = parser.parse_args()
    optimized = train.WORK / args.profile / "crown-zstd"
    if not optimized.is_file() or not args.input.is_file() or args.runs < 1:
        parser.error("Build the profile first and supply an input file and positive run count")
    profile = choices[args.profile]
    if profile["arch"] != os.uname().machine:
        parser.error("Use a profile that runs on this CPU")
    with tempfile.TemporaryDirectory() as temp:
        control = Path(temp) / "control"
        source = build.CACHE / "sources" / f"zstd-{build.ZSTD}"
        train.compile_compressor(profile, source, control, train.OPT)
        subprocess.run([train.LLVM / "llvm-strip", "--strip-all", control], check=True)
        os.sched_setaffinity(0, {max(os.sched_getaffinity(0))})
        report = measure({"control": control, "pgo_bolt": optimized}, args.input.resolve(),
                         Path(temp) / "input.zst", args.runs)
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
