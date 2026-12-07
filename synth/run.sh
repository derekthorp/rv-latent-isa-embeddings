#!/usr/bin/env bash
# Week 7: synthesise one Ibex configuration with Yosys onto Nangate45 and time it with OpenSTA.
#   synth/run.sh NAME            -> synth/out/NAME/{area.rpt, timing/, summary.tsv, yosys.log}
# The steps and constraints are lowRISC's own flow (third_party/ibex/syn: sv2v, yosys synth, dfflibmap, abc
# with a clock target, OpenSTA with their I/O budgets), re-driven here because their script fixes the
# configuration: it never sets RV32ZC (ibex_top's default is Zca+Zcb+Zcmp, under which our fusion is
# disabled by its guard), uses the latch register file where config "small" has flip-flops, and has no
# Xrvlat. Parameters (environment, defaults = config "small" as simulated in ibex/):
#   TREE=xrvlat|orig     third_party/ibex-xrvlat (patched) or third_party/ibex (unmodified)   [xrvlat]
#   XRVLAT=0..7          mask: 1 Zba shift-add, 2 indexed loads, 4 decoder fusion              [0]
#   RV32ZC=0 RV32B=0 RV32M=2 REGFILE=0 WB=0 BTALU=0     ibex_pkg enum values / bits
#   CLK=4000             clock period for the timing report, ps (lowRISC: 4000)
#   ABC_CLK=2000         delay target handed to ABC, ps (lowRISC: clock minus a 2000 ps uprate)
#   FLATTEN=1            0 keeps the module hierarchy: per-module areas, weaker optimisation
#   INSTR_IN="30 50 70"  % of the clock at which the instruction-bus inputs are stable: lowRISC's guess (30),
#                        then two later arrivals for the in2reg and instruction-bus paths only
# MHPMCounterNum stays 0, so the event counters used in simulation are not part of the area.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$(cd "$HERE/.." && pwd)"
name="${1:?name}"
TREE="${TREE:-xrvlat}"; XRVLAT="${XRVLAT:-0}"; RV32ZC="${RV32ZC:-0}"; RV32B="${RV32B:-0}"; RV32M="${RV32M:-2}"
REGFILE="${REGFILE:-0}"; WB="${WB:-0}"; BTALU="${BTALU:-0}"; CLK="${CLK:-4000}"; ABC_CLK="${ABC_CLK:-2000}"
FLATTEN="${FLATTEN:-1}"; INSTR_IN="${INSTR_IN:-30 50 70}"
case "$TREE" in xrvlat) SRC="$ROOT/third_party/ibex-xrvlat" ;; orig) SRC="$ROOT/third_party/ibex" ;; *) SRC="$TREE" ;; esac
LIB="${SYN_LIB:-$ROOT/toolchain/nangate45/NangateOpenCellLibrary_typical.lib}"
STA="${STA:-$ROOT/toolchain/opensta/bin/sta}"
[ -f "$LIB" ] || { echo "missing $LIB (synth/setup.sh)"; exit 1; }
OUT="$HERE/out/$name"
# STA_ONLY=1 re-times an existing netlist (after a change to sta.tcl) without re-synthesising it.
if [ "${STA_ONLY:-0}" = 1 ] && [ -s "$OUT/netlist.sta.v" ]; then skip_synth=1; else skip_synth=0; rm -rf "$OUT"; fi
mkdir -p "$OUT/timing"
if [ "$skip_synth" = 0 ]; then

# 1. SystemVerilog -> Verilog, once per source tree (as syn_yosys.sh; the tracer and FPGA register file are left out)
GEN="$HERE/out/_sv2v/$(basename "$SRC")"
mkdir -p "$HERE/out/_sv2v"; lock="$GEN.lock"     # parallel runs (synth/all.sh) must not convert one tree at the same time
until mkdir "$lock" 2> /dev/null; do sleep 1; done
if [ ! -f "$GEN/.done" ] || [ -n "$(find "$SRC/rtl" -newer "$GEN/.done" -name '*.sv' | head -1)" ]; then
  rm -rf "$GEN"; mkdir -p "$GEN"; P="$SRC/vendor/lowrisc_ip/ip"
  fix() { perl -pi -e 's/prim_and2/prim_generic_and2/g; s/prim_buf/prim_generic_buf/g; s/prim_clock_mux2/prim_generic_clock_mux2/g; s/prim_flop/prim_generic_flop/g' "$1"; }
  for m in prim/rtl/prim_count prim/rtl/prim_secded_inv_39_32_dec prim/rtl/prim_secded_inv_39_32_enc prim/rtl/prim_lfsr \
           prim_generic/rtl/prim_and2 prim_generic/rtl/prim_buf prim_generic/rtl/prim_clock_mux2 prim_generic/rtl/prim_flop; do
    sv2v --define=SYNTHESIS --define=YOSYS "$P/prim/rtl/prim_count_pkg.sv" "$P/prim/rtl/prim_cipher_pkg.sv" -I"$P/prim/rtl" \
      "$P/$m.sv" > "$GEN/$(basename $m).v"; fix "$GEN/$(basename $m).v"
  done
  for f in "$SRC"/rtl/*.sv; do
    b=$(basename "$f" .sv); case "$b" in *_pkg|ibex_tracer|ibex_register_file_fpga) continue ;; esac
    sv2v --define=SYNTHESIS --define=YOSYS "$SRC"/rtl/*_pkg.sv "$P/prim_generic/rtl/prim_ram_1p_pkg.sv" \
      "$P/prim/rtl/prim_secded_pkg.sv" "$P/prim/rtl/prim_util_pkg.sv" -I"$P/prim/rtl" -I"$SRC/vendor/lowrisc_ip/dv/sv/dv_utils" \
      "$f" > "$GEN/$b.v"; fix "$GEN/$b.v"
  done
  touch "$GEN/.done"
fi
rmdir "$lock"

# 2. Yosys: generic synthesis, flop and latch mapping, ABC onto the cell library with a delay target
printf 'set_driving_cell BUF_X2\nset_load 10.0 [all_outputs]\n' > "$OUT/abc.sdc"
flat=""; [ "$FLATTEN" = 1 ] && flat="-flatten"
{
  echo "read_verilog -defer -sv $SRC/syn/rtl/prim_clock_gating.v $GEN/*.v"
  for p in "Xrvlat $XRVLAT" "RV32ZC $RV32ZC" "RV32B $RV32B" "RV32M $RV32M" "RegFile $REGFILE" "WritebackStage $WB" "BranchTargetALU $BTALU"; do
    [ "$TREE" = orig ] && [ "${p%% *}" = Xrvlat ] && continue
    echo "chparam -set $p ibex_top"
  done
  echo "synth $flat -top ibex_top"
  echo "opt -purge"
  echo "techmap -map $SRC/syn/rtl/latch_map.v"
  echo "dfflibmap -liberty $LIB"
  echo "opt"
  echo "abc -liberty $LIB -constr $OUT/abc.sdc -D $ABC_CLK"
  [ "$FLATTEN" = 1 ] && echo "flatten"
  echo "clean"
  echo "tee -o $OUT/area.rpt stat -liberty $LIB"
  echo "setundef -zero"; echo "splitnets"; echo "clean"
  echo "write_verilog -noattr -noexpr -nohex -nodec $OUT/netlist.sta.v"
  echo "check"
} > "$OUT/run.ys"
yosys -q -l "$OUT/yosys.log" -s "$OUT/run.ys" > "$OUT/yosys.out" 2>&1 || { tail -20 "$OUT/yosys.log"; echo "yosys failed: $name"; exit 1; }
fi   # skip_synth

# 3. Area in gate equivalents (NAND2_X1 = 0.798 um^2 in this library)
area=$(awk '/Chip area for (top )?module/ {a=$NF} END{print a}' "$OUT/area.rpt")
cells=$(awk '$NF=="cells" {c=$1} END{print c}' "$OUT/area.rpt")
ge=$(awk -v a="$area" 'BEGIN{printf "%.1f", a/0.798}')

# 4. OpenSTA (flattened netlists only): worst slack per path group at CLK, and from the instruction bus
slacks=""
if [ "$FLATTEN" = 1 ] && [ -x "$STA" ]; then
  SYN_LIB="$LIB" SYN_NETLIST="$OUT/netlist.sta.v" SYN_CLK="$CLK" SYN_INSTR_IN="$INSTR_IN" SYN_OUT="$OUT/timing" \
    "$STA" -no_init -no_splash -exit "$HERE/sta.tcl" > "$OUT/sta.log" 2>&1 || { tail -20 "$OUT/sta.log"; echo "sta failed: $name"; exit 1; }
  slacks=$(grep -E '^(SLACK|MINPERIOD)' "$OUT/sta.log" | awk '{printf "\t%s", $3}')
fi
hdr=$(grep -E '^(SLACK|MINPERIOD)' "$OUT/sta.log" 2>/dev/null | awk '{printf "\t%s_%s", ($1 == "SLACK" ? "slack" : "minperiod"), $2}' || true)
printf 'name\ttree\txrvlat\trv32zc\trv32b\tregfile\twb\tflatten\tclk_ps\tabc_clk_ps\tinstr_in_pct\tcells\tarea_um2\tarea_ge%s\n' "$hdr" > "$OUT/summary.tsv"
printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s%s\n' "$name" "${TREE#"$ROOT/"}" "$XRVLAT" "$RV32ZC" "$RV32B" "$REGFILE" "$WB" \
  "$FLATTEN" "$CLK" "$ABC_CLK" "$INSTR_IN" "$cells" "$area" "$ge" "$slacks" >> "$OUT/summary.tsv"
tail -1 "$OUT/summary.tsv"
