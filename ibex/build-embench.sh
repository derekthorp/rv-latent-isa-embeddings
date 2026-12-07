#!/usr/bin/env bash
# Build Embench-IoT (held out) for the Ibex simple system: bare-metal harness in ibex/sw/embench/
# (crt0, cycle/event counters around benchmark(), result line on the simple system's output).
#   ibex/build-embench.sh VARIANT [prog ...]      VARIANT: base | a1a2 | zba-gcc | zba-a2 | zcmp | zcb-zcmp | zcmp-zba-a2 | a1a2a4 | zba-a2a4; default all 19 programs
#   OPTS="Os" ibex/build-embench.sh base crc32
# The benchmark sources get exactly the corpus flags (corpus/lib/embench-iot.sh, corpus/common.sh), so the
# application code is the code measured on Spike in weeks 3-5; only start-up, board support and the link
# map differ. Variants (same meaning as rewrite/build.sh):
#   base     plain compiler                                   -> run on Ibex XRVLAT=0 (and 4: fusion)
#   a1a2     rewriter wrapper, slli;add -> sh{k}add and add;l{w,bu} -> l{w,bu}.idx   -> XRVLAT=3
#   zba-gcc  -march=rv32imc_zba, GCC's own Zba code generation -> XRVLAT=1 (or 3)
#   zba-a2   both: GCC's Zba code generation, then the rewriter's add;l{w,bu} -> l{w,bu}.idx only -> XRVLAT=3
#   zcmp     -march=rv32im_zca_zcmp: stack save/restore (cm.push/pop/popret) and paired moves (cm.mva01s/mvsa01)
#            -> Ibex with IBEX_ZC=ZcaZcbZcmp (Ibex's own Zcmp, sequenced one register per cycle), XRVLAT=3
#   zcb-zcmp -march=rv32im_zca_zcb_zcmp: also Zcb's 16-bit c.lbu/c.lhu/c.sb/c.sh/c.zext/c.mul/c.not, same model
#   zcmp-zba-a2  Zcmp plus the zba-a2 route (GCC Zba, rewriter indexed loads), same model
#   a1a2a4   a1a2 plus the scaled indexed loads (A4): slli;add;l* 0 -> l*.idx.s{k}, add;l{b,h,hu} 0 -> l*.idx -> XRVLAT=3
#   zba-a2a4 zba-a2 plus A4: GCC's sh{k}add;l* 0 -> l*.idx.s{k}, and the other widths unscaled -> XRVLAT=3
# Output: ibex/build/embench/VARIANT/OPT/PROG.elf (+ .rewrite.tsv / .apptext for a1a2).
# Week 7 (per-site measurement):
#   LAYOUT=<seed>  every variant goes through the rewriter wrapper with site labels (__rvs_*, peephole.py --mark);
#                  base and zba-gcc keep their instructions (--keep) and only mark the sites a1a2a4 resp. zba-a2a4
#                  rewrite, so a site has the same name in the reference and in the rewritten binary. Seed 0 is
#                  the ordinary layout (code identical to the unmarked build); other seeds shift about half the
#                  functions by two bytes (peephole.py --layout). Output: VARIANT-L<seed>/.
#   XFLAGS="..." XTAG=name   extra compiler flags for the benchmark sources (e.g. -fno-schedule-insns2);
#                  output VARIANT+name[-L<seed>]/.
set -euo pipefail
source "$(dirname "$0")/env.sh"
variant="${1:?variant: base | a1a2 | zba-gcc | zba-a2 | zcmp | zcb-zcmp | zcmp-zba-a2 | a1a2a4 | zba-a2a4}"; shift
OPTS="${OPTS:-Os O2}"
SRC="$REPO_ROOT/third_party/embench-iot"
CFG="$REPO_ROOT/corpus/lib/embench-iot"          # config.h (GLOBAL_SCALE_FACTOR 1); its boardsupport.c is
HARNESS="$IBEX_DIR/sw/embench"                   # replaced by ours in libembibex.a
LAYOUT="${LAYOUT:-}"; XFLAGS="${XFLAGS:-}"; XTAG="${XTAG:-}"
[ -z "$XFLAGS" ] || [ -n "$XTAG" ] || { echo "XFLAGS needs XTAG (a name for the output directory)"; exit 1; }
OUT="$BUILD/embench/$variant${XTAG:++$XTAG}${LAYOUT:+-L$LAYOUT}"
REAL_CC="${RV_PREFIX}gcc"
TARGET="-march=rv32imc -mabi=ilp32"
CC="$REAL_CC"
case "$variant" in
  base) ;;
  a1a2) CC="$REPO_ROOT/rewrite/cc-rewrite.sh"
        export REWRITE_PATTERNS=a1,a2 REWRITE_REAL_CC="$REAL_CC" REWRITE_SIZE="${RV_PREFIX}size"
        export REWRITE_PYTHON="${REWRITE_PYTHON:-$REPO_ROOT/.venv/bin/python}" ;;
  zba-gcc) TARGET="-march=rv32imc_zba -mabi=ilp32" ;;
  zba-a2) TARGET="-march=rv32imc_zba -mabi=ilp32"; CC="$REPO_ROOT/rewrite/cc-rewrite.sh"
        export REWRITE_PATTERNS=a2 REWRITE_REAL_CC="$REAL_CC" REWRITE_SIZE="${RV_PREFIX}size"
        export REWRITE_PYTHON="${REWRITE_PYTHON:-$REPO_ROOT/.venv/bin/python}" ;;
  a1a2a4) CC="$REPO_ROOT/rewrite/cc-rewrite.sh"
        export REWRITE_PATTERNS=a1,a2,a4 REWRITE_REAL_CC="$REAL_CC" REWRITE_SIZE="${RV_PREFIX}size"
        export REWRITE_PYTHON="${REWRITE_PYTHON:-$REPO_ROOT/.venv/bin/python}" ;;
  zba-a2a4) TARGET="-march=rv32imc_zba -mabi=ilp32"; CC="$REPO_ROOT/rewrite/cc-rewrite.sh"
        export REWRITE_PATTERNS=a2,a4 REWRITE_REAL_CC="$REAL_CC" REWRITE_SIZE="${RV_PREFIX}size"
        export REWRITE_PYTHON="${REWRITE_PYTHON:-$REPO_ROOT/.venv/bin/python}" ;;
  zcmp) TARGET="-march=rv32im_zca_zcmp -mabi=ilp32" ;;
  zcb-zcmp) TARGET="-march=rv32im_zca_zcb_zcmp -mabi=ilp32" ;;
  zcmp-zba-a2) TARGET="-march=rv32im_zca_zcmp_zba -mabi=ilp32"; CC="$REPO_ROOT/rewrite/cc-rewrite.sh"
        export REWRITE_PATTERNS=a2 REWRITE_REAL_CC="$REAL_CC" REWRITE_SIZE="${RV_PREFIX}size"
        export REWRITE_PYTHON="${REWRITE_PYTHON:-$REPO_ROOT/.venv/bin/python}" ;;
  *) echo "unknown variant $variant"; exit 1 ;;
esac
if [ -n "$LAYOUT" ]; then
  export REWRITE_MARK=1 REWRITE_LAYOUT="$LAYOUT" REWRITE_REAL_CC="$REAL_CC" REWRITE_SIZE="${RV_PREFIX}size"
  export REWRITE_PYTHON="${REWRITE_PYTHON:-$REPO_ROOT/.venv/bin/python}"
  case "$variant" in
    base)    CC="$REPO_ROOT/rewrite/cc-rewrite.sh"; export REWRITE_PATTERNS=a1,a2,a4 REWRITE_KEEP=1 ;;
    zba-gcc) CC="$REPO_ROOT/rewrite/cc-rewrite.sh"; export REWRITE_PATTERNS=a2,a4 REWRITE_KEEP=1 ;;
    a1a2a4|zba-a2a4) ;;
    *) echo "LAYOUT supports base, a1a2a4, zba-gcc, zba-a2a4"; exit 1 ;;
  esac
fi

# Harness library: start-up code and board support (Zicsr for the counter CSRs), never rewritten.
LIB="$OUT/lib"; mkdir -p "$LIB"
"$REAL_CC" $RV_ARCH -O2 -g -c "$HARNESS/crt0.S" -o "$LIB/crt0.o"
"$REAL_CC" $RV_ARCH -O2 -g -ffunction-sections -c "$HARNESS/boardsupport.c" -o "$LIB/boardsupport.o"
rm -f "$LIB/libembibex.a"; "${RV_PREFIX}ar" rcs "$LIB/libembibex.a" "$LIB/crt0.o" "$LIB/boardsupport.o"

progs=("$@"); [ ${#progs[@]} -gt 0 ] || progs=($(cd "$SRC/src" && ls -d */ | tr -d /))
for opt in $OPTS; do
  mkdir -p "$OUT/$opt"
  for prog in "${progs[@]}"; do
    extra=()
    [ "$prog" = wikisort ] && extra=(-std=gnu17)   # as corpus/lib/embench-iot.sh
    # corpus/common.sh: $TARGET_FLAGS -$opt $COMMON_CFLAGS, then the embench-iot.sh arguments
    $CC $TARGET -"$opt" $XFLAGS -g -Wno-unknown-pragmas -Wno-implicit-function-declaration \
      -I"$SRC/support" -I"$CFG" -DHAVE_CONFIG_H -DGLOBAL_SCALE_FACTOR=1 -DWARMUP_HEAT=1 -ffunction-sections \
      "${extra[@]}" -nostartfiles -T "$HARNESS/link.ld" \
      -o "$OUT/$opt/$prog.elf" \
      "$SRC"/support/main.c "$SRC"/support/beebsc.c "$SRC"/support/chip.c "$SRC/src/$prog/"*.c \
      -L"$LIB" -Wl,--whole-archive -lembibex -Wl,--no-whole-archive -Wl,--no-warn-rwx-segments -lm \
      > "$OUT/$opt/$prog.build.log" 2>&1 || { echo "FAIL $variant/$opt/$prog"; tail -5 "$OUT/$opt/$prog.build.log"; exit 1; }
    printf '  %-8s %-3s %-15s text=%s\n' "$variant" "$opt" "$prog" \
      "$("${RV_PREFIX}size" -A "$OUT/$opt/$prog.elf" | awk '$1==".text"{print $2}')"
  done
done
