#!/usr/bin/env bash
# Run ibex/test/misaligned.py on every model that has the indexed loads: x3 and x7 (2-stage), x3 with the
# writeback stage. Passes only if each prints MISALIGNED PASS.   ibex/test/misaligned.sh
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$HERE/../env.sh"
OUT="$BUILD/test-misaligned"; mkdir -p "$OUT"
python3 "$HERE/misaligned.py" "$OUT/misaligned.S"
"${RV_PREFIX}gcc" -march=rv32imc_zicsr -mabi=ilp32 -nostdlib -nostartfiles -static \
  -T "$IBEX_SRC_ORIG/examples/sw/simple_system/common/link.ld" -Wl,--no-warn-rwx-segments "$OUT/misaligned.S" -o "$OUT/misaligned.elf" || exit 1
fail=0
for cfg in "3:" "7:" "3:1"; do
  x="${cfg%%:*}"; wb="${cfg#*:}"
  line=$(XRVLAT=$x IBEX_WB=$wb "$IBEX_DIR/run.sh" "$OUT/misaligned.elf" 2>&1 | grep -m1 '^MISALIGNED' || true)
  printf 'x%s%s  %s\n' "$x" "${wb:+-wb}" "${line:-no result line}"
  case "$line" in "MISALIGNED PASS"*) ;; *) fail=1 ;; esac
done
exit $fail
