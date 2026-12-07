#!/usr/bin/env bash
# Build the Ibex simple-system Verilator model with FuseSoC.
#   ibex/build-sim.sh                     # "small" config -> ibex/build/sim-small/
#   IBEX_CONFIG=maxperf ibex/build-sim.sh # any named config from third_party/ibex/ibex_configs.yaml
# On top of the named config we set MHPMCounterNum=10 (IBEX_EXTRA_OPTS overrides) so the
# mhpmcounter3..12 event counters (fetch wait, loads, branches, mul/div wait, ...) exist; the
# "small" config has none. Counters do not change pipeline timing.
# IBEX_ZC=ZcaZcbZcmp XRVLAT=3 ibex/build-sim.sh   # Ibex's Zcb/Zcmp in place of the config's Zca (env.sh)
# IBEX_WB=1 XRVLAT=3 ibex/build-sim.sh            # 3-stage pipeline (writeback stage), build dir suffix -wb
# Extra FuseSoC parameter overrides can follow, e.g. ibex/build-sim.sh --RV32M=ibex_pkg::RV32MSlow
set -euo pipefail
source "$(dirname "$0")/env.sh"
verilator --version
mkdir -p "$SIM_BUILD"
cd "$IBEX_SRC"
OPTS=$(python util/ibex_config.py "$IBEX_CONFIG" fusesoc_opts)
# Patched tree: one more counter (mhpmcounter13 = fused pairs retired) and the extension mask.
if [ -n "$XRVLAT" ]; then
  OPTS="$OPTS ${IBEX_EXTRA_OPTS---MHPMCounterNum=11} --Xrvlat=$XRVLAT"
else
  OPTS="$OPTS ${IBEX_EXTRA_OPTS---MHPMCounterNum=10}"
fi
if [ -n "$IBEX_ZC" ]; then
  OPTS="$(echo "$OPTS" | sed 's/--RV32ZC=[^ ]*//') --RV32ZC=ibex_pkg::RV32$IBEX_ZC"
fi
if [ -n "$IBEX_WB" ]; then
  OPTS="$(echo "$OPTS" | sed 's/--WritebackStage=[^ ]*//') --WritebackStage=1"
fi
echo "fusesoc opts: $OPTS $*"
fusesoc --cores-root=. run --target=sim --setup --build --build-root="$SIM_BUILD" \
  lowrisc:ibex:ibex_simple_system $OPTS "$@" 2>&1 | tee "$SIM_BUILD/build.out"
test -x "$SIM_BIN" && echo "built $SIM_BIN"
