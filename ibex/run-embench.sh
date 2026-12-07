#!/usr/bin/env bash
# Run one Embench-IoT build variant (ibex/build-embench.sh) on one Ibex model and tabulate the counters.
#   ibex/run-embench.sh VARIANT XRVLAT        e.g. base 0 | base 4 | a1a2 3 | zba-gcc 3
#   JOBS=6 ibex/run-embench.sh base 4          (parallel simulations; default: half the cores)
# IBEX_ZC=ZcaZcbZcmp selects the simulator with Ibex's Zcb/Zcmp (env.sh); the table gets a -ZcaZcbZcmp suffix.
# IBEX_WB=1 selects the 3-stage simulator (env.sh); tables and profiles get a -wb suffix.
# XRVLAT "orig" runs the unmodified Ibex. Output: ibex/results/embench/VARIANT-xXRVLAT.tsv with
#   opt prog rc mcycle minstret hpm3 .. hpm13
# rc 0 = verify_benchmark() accepted the result; any trap prints "EMBENCH TRAP" and fails the row.
# Counters cover benchmark() only (start_trigger .. stop_trigger); hpm13 = fused pairs retired.
# PROFILE=1 (week 7) also keeps a per-PC cycle profile of the timed region for every run
# (ibex/profile_trace.py) in ibex/build/profile/VARIANT-xXRVLAT/OPT/PROG.tsv; a row fails unless the profile's
# cycle and retirement totals equal mcycle and minstret exactly.
set -euo pipefail
source "$(dirname "$0")/env.sh"
variant="${1:?variant}"; x="${2:?xrvlat (0-7 or orig)}"
[ "$x" = orig ] && unset XRVLAT || export XRVLAT="$x"
JOBS="${JOBS:-$(( NPROC / 2 ))}"
RES="$IBEX_DIR/results/embench"; mkdir -p "$RES"
out="$RES/$variant-x$x${IBEX_ZC:+-$IBEX_ZC}${IBEX_WB:+-wb}.tsv"
elfs=$(ls "$BUILD/embench/$variant"/*/*.elf)
one() {   # elf
  local elf="$1" opt prog line
  opt=$(basename "$(dirname "$elf")"); prog=$(basename "$elf" .elf)
  line=$(RUN_NAME="emb-$variant-$opt-$prog" timeout 3600 "$IBEX_DIR/run.sh" "$elf" 2>&1 | grep -m1 '^EMBENCH' || true)
  if [ "${PROFILE:-0}" = 1 ]; then
    local prof="$BUILD/run/$IBEX_CONFIG${XRVLAT:+-x$XRVLAT}${IBEX_ZC:+-$IBEX_ZC}${IBEX_WB:+-wb}/emb-$variant-$opt-$prog/profile.tsv"
    local dst="$BUILD/profile/$variant-x$x${IBEX_ZC:+-$IBEX_ZC}${IBEX_WB:+-wb}/$opt"; mkdir -p "$dst"
    local want got
    want=$(echo "$line" | sed -n 's/.*mcycle=\([0-9]*\) minstret=\([0-9]*\).*/window_cycles=\1 window_retired=\2 complete=1/p')
    got=$(head -1 "$prof" 2>/dev/null | sed 's/^# //' | tr '\t' ' ')
    if [ -n "$want" ] && [ "$want" = "$got" ]; then cp "$prof" "$dst/$prog.tsv"
    else line="PROFILE MISMATCH counters[$want] profile[$got]"; fi
  fi
  case "$line" in
    "EMBENCH rc="*) printf '%s\t%s\t%s\n' "$opt" "$prog" \
        "$(echo "$line" | sed 's/^EMBENCH //' | tr ' ' '\n' | cut -d= -f2 | paste -sd '\t' -)" ;;
    *) printf '%s\t%s\tERROR %s\n' "$opt" "$prog" "${line:-no result line}" ;;
  esac
}
export -f one; export variant IBEX_DIR BUILD IBEX_CONFIG IBEX_ZC IBEX_WB x PROFILE="${PROFILE:-0}"
{
  printf 'opt\tprog\trc\tmcycle\tminstret'; for i in $(seq 3 13); do printf '\thpm%s' "$i"; done; printf '\n'
  echo "$elfs" | xargs -P "$JOBS" -I{} bash -c 'one "$@"' _ {} | sort -k1,1r -k2,2
} > "$out.tmp"
mv "$out.tmp" "$out"
bad=$(awk -F'\t' 'NR>1 && $3!="0"' "$out" | wc -l | tr -d ' ')
echo "wrote $out ($(($(wc -l < "$out") - 1)) builds, $bad failing)"
[ "$bad" = 0 ]
