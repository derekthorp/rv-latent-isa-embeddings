#!/usr/bin/env bash
# Build and run the held-out suite (Embench-IoT, CoreMark) in one rewriter variant, through the unchanged
# corpus drivers (corpus/lib/embench-iot.sh, coremark.sh) with their flags from the manifests.
#   rewrite/build.sh VARIANT [lib ...]        libs default: embench-iot coremark
# Variants (outputs under rewrite/out/VARIANT/corpus/{build,counts,builds}):
#   baseline   plain compiler, unpatched Spike (toolchain/spike): must reproduce corpus/builds/*.tsv and corpus/counts
#   null       the wrapper with no patterns, unpatched Spike: checks the -S / -c path is byte-identical to baseline
#   a1         shift-add -> Zba sh{k}add            (patched Spike, --isa=rv32imac_zba_xrvlat)
#   a2         add-then-load -> lw.idx / lbu.idx    (patched Spike)
#   a1a2       both
#   zba-gcc    compiler route: -march=rv32imc_zba, no rewriter (how many sh{k}add GCC emits itself)
#   zba-a2     GCC's Zba, then the rewriter's add-then-load only (the best Ibex route, F20)
#   a1a2a4     a1a2 plus the scaled indexed loads (A4, after week 6)
#   zba-a2a4   zba-a2 plus A4 (GCC's sh{k}add;l* 0 -> l*.idx.s{k})
#   zcmp, zcb-zcmp, zcmp-zba-a2   standard Zcmp (push/pop, paired moves), with Zcb, and with zba-a2 (Spike's
#              own Zcb/Zcmp on the patched build); the Ibex week-6 follow-up checks these binaries' output here
#   clang, clang-zba   (week 7) the same sources through Clang (rewrite/clang-rv32.sh), plain and with
#              -march=rv32imc_zba: are the candidate patterns a GCC idiom or an ISA gap? (learned/candidate_scan.py --root)
# Compiler experiment (week 7, F29): XTAG=name [XFLAGS="..."] [OPTS="O0 O1"] builds any variant with extra
#   compiler flags and/or other optimisation levels into rewrite/out/VARIANT+name, e.g.
#   XTAG=nosched XFLAGS="-fno-schedule-insns -fno-schedule-insns2" OPTS=O2 rewrite/build.sh a1a2a4 embench-iot
# Every variant writes stdout per program to counts/<lib>/<opt>/<prog>.stdout; rewrite/compare.py diffs them.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
variant="${1:?variant}"; shift || true
libs=("$@"); [ ${#libs[@]} -gt 0 ] || libs=(embench-iot coremark)
export OUT_ROOT="$ROOT/rewrite/out/$variant"; mkdir -p "$OUT_ROOT"
export PATH="$ROOT/toolchain/rv32imc/bin-compat:$PATH"
SPIKE_EXT="$ROOT/toolchain/spike-ext/bin/spike"
case "$variant" in
  baseline) ;;
  null)     export CC="$ROOT/rewrite/cc-rewrite.sh" REWRITE_PATTERNS=none ;;
  a1)       export CC="$ROOT/rewrite/cc-rewrite.sh" REWRITE_PATTERNS=a1    SPIKE="$SPIKE_EXT" SPIKE_ISA=rv32imac_zba_xrvlat ;;
  a2)       export CC="$ROOT/rewrite/cc-rewrite.sh" REWRITE_PATTERNS=a2    SPIKE="$SPIKE_EXT" SPIKE_ISA=rv32imac_zba_xrvlat ;;
  a1a2)     export CC="$ROOT/rewrite/cc-rewrite.sh" REWRITE_PATTERNS=a1,a2 SPIKE="$SPIKE_EXT" SPIKE_ISA=rv32imac_zba_xrvlat ;;
  zba-gcc)  export TARGET_FLAGS="-march=rv32imc_zba -mabi=ilp32" SPIKE="$SPIKE_EXT" SPIKE_ISA=rv32imac_zba_xrvlat ;;
  zba-a2)   export TARGET_FLAGS="-march=rv32imc_zba -mabi=ilp32" CC="$ROOT/rewrite/cc-rewrite.sh" REWRITE_PATTERNS=a2 SPIKE="$SPIKE_EXT" SPIKE_ISA=rv32imac_zba_xrvlat ;;
  a1a2a4)   export CC="$ROOT/rewrite/cc-rewrite.sh" REWRITE_PATTERNS=a1,a2,a4 SPIKE="$SPIKE_EXT" SPIKE_ISA=rv32imac_zba_xrvlat ;;
  zba-a2a4) export TARGET_FLAGS="-march=rv32imc_zba -mabi=ilp32" CC="$ROOT/rewrite/cc-rewrite.sh" REWRITE_PATTERNS=a2,a4 SPIKE="$SPIKE_EXT" SPIKE_ISA=rv32imac_zba_xrvlat ;;
  zcmp)     export TARGET_FLAGS="-march=rv32im_zca_zcmp -mabi=ilp32" SPIKE="$SPIKE_EXT" SPIKE_ISA=rv32imac_zcb_zcmp_zba_xrvlat ;;
  zcb-zcmp) export TARGET_FLAGS="-march=rv32im_zca_zcb_zcmp -mabi=ilp32" SPIKE="$SPIKE_EXT" SPIKE_ISA=rv32imac_zcb_zcmp_zba_xrvlat ;;
  zcmp-zba-a2) export TARGET_FLAGS="-march=rv32im_zca_zcmp_zba -mabi=ilp32" CC="$ROOT/rewrite/cc-rewrite.sh" REWRITE_PATTERNS=a2 SPIKE="$SPIKE_EXT" SPIKE_ISA=rv32imac_zcb_zcmp_zba_xrvlat ;;
  clang)     export CC="$ROOT/rewrite/clang-rv32.sh" ;;
  clang-zba) export CC="$ROOT/rewrite/clang-rv32.sh" TARGET_FLAGS="-march=rv32imc_zba -mabi=ilp32" SPIKE="$SPIKE_EXT" SPIKE_ISA=rv32imac_zba_xrvlat ;;
  *) echo "unknown variant $variant"; exit 1 ;;
esac
if [ -n "${XTAG:-}" ]; then
  export OUT_ROOT="$ROOT/rewrite/out/$variant+$XTAG"; mkdir -p "$OUT_ROOT"
  export TARGET_FLAGS="${TARGET_FLAGS:--march=rv32imc -mabi=ilp32} ${XFLAGS:-}"
fi
for lib in "${libs[@]}"; do
  echo "== $variant${XTAG:++$XTAG}: $lib"
  FORCE="${FORCE:-1}" "$ROOT/corpus/lib/$lib.sh"
done
