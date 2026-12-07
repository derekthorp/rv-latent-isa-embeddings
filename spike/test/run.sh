#!/usr/bin/env bash
# Build spike/test/idx_test.c with the project toolchain and run it on the patched Spike (positive) and on
# the unpatched one (negative: lw.idx must be an illegal instruction there). Exit 0 only if both hold.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
export PATH="$ROOT/toolchain/rv32imc/bin-compat:$PATH"
PK32="$ROOT/toolchain/pk32/riscv32-unknown-elf/bin/pk"
OUT="$ROOT/spike/test/out"; mkdir -p "$OUT"
riscv64-unknown-elf-gcc -march=rv32imc -mabi=ilp32 -O1 -g -o "$OUT/idx_test.elf" "$ROOT/spike/test/idx_test.c" || exit 1
riscv64-unknown-elf-objdump -d "$OUT/idx_test.elf" | grep -c '\.insn\|0x0b\b' > /dev/null
echo "-- patched spike, --isa=rv32imac_zba_xrvlat"
"$ROOT/toolchain/spike-ext/bin/spike" --isa=rv32imac_zba_xrvlat "$PK32" "$OUT/idx_test.elf"; pos=$?
echo "   exit $pos"
echo "-- patched spike without xrvlat in the ISA string (must fail)"
"$ROOT/toolchain/spike-ext/bin/spike" --isa=rv32imac_zba "$PK32" "$OUT/idx_test.elf" > "$OUT/neg1.txt" 2>&1; neg1=$?
echo "   exit $neg1: $(head -c 200 "$OUT/neg1.txt" | tr '\n' ' ')"
echo "-- unpatched spike (must fail)"
"$( [ -x "$ROOT/toolchain/spike/bin/spike" ] && echo "$ROOT/toolchain/spike/bin/spike" || command -v spike )" --isa=rv32imac_zba "$PK32" "$OUT/idx_test.elf" > "$OUT/neg2.txt" 2>&1; neg2=$?
echo "   exit $neg2: $(head -c 200 "$OUT/neg2.txt" | tr '\n' ' ')"
echo "-- disassembly of the custom instructions in the patched Spike's commit log"
"$ROOT/toolchain/spike-ext/bin/spike" --isa=rv32imac_zba_xrvlat --log-commits "$PK32" "$OUT/idx_test.elf" 2>&1 >/dev/null | grep -m 3 -E '\(0x[0-9a-f]{6}[08]b\)' || true   # opcode 0001011: low byte 0x0b or 0x8b
[ "$pos" -eq 0 ] && [ "$neg1" -ne 0 ] && [ "$neg2" -ne 0 ] && echo "ALL OK" || { echo "NOT OK"; exit 1; }
