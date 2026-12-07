# Third-party notices

This project's own code and data are under the MIT license (`LICENSE`). The material below is derived
from, or describes, third-party projects and keeps their licenses. Upstream sources are not included:
`corpus/fetch.sh`, `ibex/setup.sh` and `synth/setup.sh` clone them at pinned commits into the gitignored
`third_party/` and `toolchain/` directories.

## Code and files derived from third-party projects

| Component | Where in this repository | License | Upstream |
|---|---|---|---|
| lowRISC Ibex: RTL patch | `ibex/patches/` | Apache-2.0 (`LICENSES/Apache-2.0.txt`), Ibex NOTICE in `LICENSES/ibex-NOTICE.txt` | https://github.com/lowRISC/ibex |
| Ibex's CoreMark port (`core_portme.*`, `ee_printf.c`; `core_portme.c` modified, as its header states) | `ibex/sw/coremark/` | Apache-2.0; the "see LICENSE" in these headers refers to `LICENSES/Apache-2.0.txt` | https://github.com/lowRISC/ibex, https://github.com/eembc/coremark |
| Spike (riscv-isa-sim): instruction patch | `spike/patches/` | BSD-3-Clause (`LICENSES/spike-BSD-3-Clause.txt`) | https://github.com/riscv-software-src/riscv-isa-sim |
| Mbed TLS / TF-PSA-Crypto: build-time generated files | `corpus/lib/mbedtls/gen/` | Apache-2.0 OR GPL-2.0-or-later | https://github.com/Mbed-TLS/mbedtls |
| GNU ld default linker script | `corpus/lib/picolibc/pk.ld` | FSF all-permissive (notice kept in the file) | https://sourceware.org/binutils/ |
| MiBench: small build patches | `corpus/lib/mibench/patches/` | each patch is offered under the license of the file it modifies (GPL for dijkstra and patricia, SSLeay-style for blowfish) | https://github.com/embecosm/mibench |

The Embench harness start-up code and linker script in `ibex/sw/embench/` were written for this project,
following the structure of Ibex's simple-system examples.

## Measurements of third-party programs

The count tables (`corpus/counts/`, `rewrite/out/`), result tables and findings contain only measurements
(instruction addresses, sizes, execution counts, abstracted instruction patterns and statistics) of programs
built from the projects below; no source code or disassembly listings of them are included.

| Project | License(s) of the measured programs | Upstream (commits pinned in `corpus/manifest.tsv`) |
|---|---|---|
| zlib | Zlib | https://github.com/madler/zlib |
| Lua | MIT | https://github.com/lua/lua |
| SQLite | public domain | https://sqlite.org |
| littlefs | BSD-3-Clause | https://github.com/littlefs-project/littlefs |
| FreeRTOS-Kernel | MIT | https://github.com/FreeRTOS/FreeRTOS-Kernel |
| Zephyr | Apache-2.0 | https://github.com/zephyrproject-rtos/zephyr |
| picolibc | BSD-family | https://github.com/picolibc/picolibc |
| Mbed TLS | Apache-2.0 OR GPL-2.0-or-later | https://github.com/Mbed-TLS/mbedtls |
| MiBench | mixed per program (public domain, GPL, SSLeay, IJG; SUSAN is for research use only) | https://github.com/embecosm/mibench |
| TACLeBench | mixed per benchmark (permissive, GPL/LGPL, SUSAN research-only, a few unstated) | https://github.com/tacle/tacle-bench |
| Embench-IoT | GPL-3.0-or-later (mostly) | https://github.com/embench/embench-iot |
| CoreMark | Apache-2.0 | https://github.com/eembc/coremark |

Acknowledgements requested by some of the measured benchmarks: the SNU real-time benchmark suite
(binarysearch, insertsort, ludcmp, minver, adpcm) and the Independent JPEG Group (cjpeg, djpeg).

The CoreMark numbers in `ibex/results/` come from a modified port run in simulation for this project's
measurements. They are not official or certified CoreMark scores.
