# CrownOS Zen 3 compressor measurements

The test used the included znver3 build of crown-zstd on a cloud machine
with an AMD EPYC 7763. The control used Clang 19, the same CPU flags,
-O3 and ThinLTO. Only the release build used PGO and BOLT.
The table gives the median elapsed time across two batches of 16 timed
runs per binary. Negative changes mean less time. The measurements vary
between runs. They apply to these files on this machine.

| Input | Action | Control (ms) | PGO + BOLT (ms) | Change in time |
| --- | --- | ---: | ---: | ---: |
| LLVM compiler-rt sources | Compress | 142.99 | 139.25 | −2.6% |
| LLVM compiler-rt sources | Decompress | 38.32 | 38.53 | +0.5% |
| CrownOS files and assets | Compress | 235.80 | 248.60 | +5.4% |
| CrownOS files and assets | Decompress | 31.29 | 28.74 | −8.2% |

Each batch pinned both programs to one logical CPU, alternated execution
order and excluded two warm-up runs per program. The test used level 3 and
one compression worker. Both binaries restored the original files. The
source archive went from 42,618,880 to 3,930,029 bytes. The assets went
from 49,797,120 to 47,640,140 bytes. Neither input was used for training.

The four JSON files contain all timed samples, input hashes and the
release binary hash. The SHA-256 of the control was
`956694b580c817eeebd57ac1aab058ee97014c45d7930569129b24a4ea896215`.

To repeat this comparison, build znver3 on a compatible Linux computer.
From the CrownOS directory, run the commands below twice and save each
JSON result. The second archive requires a full crownos-iso checkout at
1887e03bedc155d8b995c59b29bc7af9883532b5.

```sh
xz -dc .build/compiler-rt-19.1.7.src.tar.xz > .build/sources.tar
git -C crownos-iso archive HEAD defaults dotfiles packaging scripts docs > .build/assets.tar
python3 scripts/benchmark_compressor.py znver3 .build/sources.tar
python3 scripts/benchmark_compressor.py znver3 .build/assets.tar
```
