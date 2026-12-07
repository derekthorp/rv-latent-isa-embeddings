#!/usr/bin/env bash
# Run one ELF on the Verilator simple system and print its stdout and the performance counters.
#   ibex/run.sh build/sw/hello_test.elf            (path relative to ibex/ or absolute)
#   TRACE=1 ibex/run.sh build/sw/coremark.elf      # also write the Ibex instruction trace
#   PROFILE=1 ibex/run.sh build/embench/base/O2/crc32.elf   # per-PC cycle profile of the timed region
#     (profile.tsv, ibex/profile_trace.py): the trace goes down a named pipe into the reducer, never to disk
# Outputs go to ibex/build/run/<config>/<prog>/: ibex_simple_system.log (program stdout),
# ibex_simple_system_pcount.csv (counters), sim.out (simulator console), trace_core_*.log.
set -euo pipefail
source "$(dirname "$0")/env.sh"
ELF="$1"; shift || true
case "$ELF" in /*) ;; *) ELF="$IBEX_DIR/$ELF" ;; esac
PROG="${RUN_NAME:-$(basename "$ELF" .elf)}"   # RUN_NAME: unique run directory name
RUN="$BUILD/run/$IBEX_CONFIG${XRVLAT:+-x$XRVLAT}${IBEX_ZC:+-$IBEX_ZC}${IBEX_WB:+-wb}/$PROG"
rm -rf "$RUN"; mkdir -p "$RUN"; cd "$RUN"
TRACER=+ibex_tracer_enable=0
[ "${TRACE:-0}" = 1 ] && TRACER=+ibex_tracer_enable=1
if [ "${PROFILE:-0}" = 1 ]; then
  # The tracer opens trace_core_<hartid>.log in the run directory; make that name a FIFO and reduce on the fly.
  TRACER=+ibex_tracer_enable=1
  mkfifo trace_core_00000000.log
  python3 "$IBEX_DIR/profile_trace.py" trace_core_00000000.log profile.tsv & reducer=$!
fi
"$SIM_BIN" --meminit=ram,"$ELF" "$TRACER" "$@" > sim.out 2>&1 || { cat sim.out; [ -z "${reducer:-}" ] || kill "$reducer" 2>/dev/null; exit 1; }
if [ -n "${reducer:-}" ]; then wait "$reducer"; rm -f trace_core_00000000.log; fi
echo "== program stdout (${RUN#"$ROOT/"}/ibex_simple_system.log)"
cat ibex_simple_system.log
echo "== simulator"
cat sim.out
