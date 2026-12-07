#!/usr/bin/env bash
# Build the patched Spike (custom-0 indexed loads l{b,h,w,bu,hu}.idx with scale, extension name xrvlat; docs/isa_ext.md) into toolchain/spike-ext.
# The patch lives in spike/patches/ and is applied to a copy of the pinned riscv-isa-sim checkout that
# scripts/setup-toolchain.sh made in toolchain/riscv-isa-sim-src (the unpatched reference stays untouched).
#   spike/build.sh            apply patches to a fresh copy if needed, configure, make, install
#   REGEN=1 spike/build.sh    regenerate spike/patches/0001-xrvlat-indexed-loads.patch from the edited copy
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC="$ROOT/toolchain/riscv-isa-sim-src"; EXT="$ROOT/toolchain/riscv-isa-sim-ext-src"; PATCHES="$ROOT/spike/patches"
if [ "$(uname)" = Darwin ]; then JOBS="${JOBS:-$(sysctl -n hw.ncpu)}"; else JOBS="${JOBS:-$(nproc)}"; fi

if [ "${REGEN:-0}" = 1 ]; then
  mkdir -p "$PATCHES"
  git -C "$EXT" add -N riscv/insns/lb_idx.h riscv/insns/lh_idx.h riscv/insns/lw_idx.h riscv/insns/lbu_idx.h riscv/insns/lhu_idx.h
  git -C "$EXT" diff HEAD -- riscv disasm > "$PATCHES/0001-xrvlat-indexed-loads.patch"
  echo "wrote $PATCHES/0001-xrvlat-indexed-loads.patch ($(wc -l < "$PATCHES/0001-xrvlat-indexed-loads.patch") lines)"
  exit 0
fi

[ -d "$SRC/.git" ] || { echo "run scripts/setup-toolchain.sh (stage spike) first: $SRC missing"; exit 1; }
if [ ! -d "$EXT/.git" ]; then
  mkdir -p "$EXT"; tar --exclude=./build -cf - -C "$SRC" . | tar -xf - -C "$EXT"
fi
if [ ! -f "$EXT/riscv/insns/lw_idx.h" ]; then
  # The tar copy keeps the index but not the stat data git cached; refresh it or --index refuses (macOS).
  git -C "$EXT" update-index -q --refresh || true
  for p in "$PATCHES"/*.patch; do git -C "$EXT" apply --index "$p"; done
fi
[ -f "$EXT/riscv/insns/lw_idx.h" ] || { echo "patch not applied"; exit 1; }
mkdir -p "$EXT/build"
( cd "$EXT/build" && [ -f Makefile ] || ../configure --prefix="$ROOT/toolchain/spike-ext" )
( cd "$EXT/build" && make -j"$JOBS" && make install )
"$ROOT/toolchain/spike-ext/bin/spike" --isa=rv32imac_zba_xrvlat --help 2>&1 | head -1
echo "ok: $ROOT/toolchain/spike-ext/bin/spike"
