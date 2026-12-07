#!/usr/bin/env bash
# Compiler wrapper: behaves like riscv64-unknown-elf-gcc (the corpus drivers call `$CC $flags -o x.elf
# <args> src.c ... -lm`) but routes every C source through rewrite/peephole.py:
#   1. gcc <flags> -S            each .c -> <elf>.s/<n>-<name>.s     (original flags, no linker inputs)
#   2. peephole.py               -> <elf>.s/<n>-<name>.rw.s          (REWRITE_PATTERNS, default a1,a2; 'none' = null rewrite)
#   3. gcc <flags> -march+zba -c -> <elf>.s/<n>-<name>.o             (Zba needed only for the sh{k}add mnemonics; .insn needs nothing)
#   4. gcc <flags> -o <elf> *.o  (the original link line, so newlib/libgcc are untouched)
# Rewritten sites are appended to <elf>.rewrite.tsv (file, pattern, form, count), and the summed .text size of
# the program's own objects to <elf>.apptext (so static savings can be reported on app-only code, F10).
# Week 7 (per-site measurement): REWRITE_MARK=1 labels every site (peephole.py --mark <n>), REWRITE_KEEP=1 labels
# without rewriting (the reference binary), REWRITE_LAYOUT=<seed> selects an alternative code layout.
# Without a -o ELF and at least one .c input the wrapper just execs the real compiler.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; ROOT="$(cd "$HERE/.." && pwd)"
REAL_CC="${REWRITE_REAL_CC:-riscv64-unknown-elf-gcc}"
PY="${REWRITE_PYTHON:-$ROOT/.venv/bin/python}"
PATTERNS="${REWRITE_PATTERNS:-a1,a2}"
SIZE="${REWRITE_SIZE:-riscv64-unknown-elf-size}"

# cargs: everything but -o, the C sources and linker inputs (compile steps); largs: linker inputs (-l, -L, -Wl,),
# which must come AFTER the objects on the link line (an archive before the objects resolves nothing: -lm).
cargs=(); largs=(); srcs=(); out=""; march=""; orig=("$@")
while [ $# -gt 0 ]; do
  case "$1" in
    -o) out="$2"; shift 2; continue ;;
    *.c) srcs+=("$1"); shift; continue ;;
    -march=*) march="${1#-march=}" ;;
  esac
  case "$1" in -l*|-L*|-Wl,*) largs+=("$1") ;; *) cargs+=("$1") ;; esac
  shift
done
if [ -z "$out" ] || [ ${#srcs[@]} -eq 0 ]; then exec "$REAL_CC" "${orig[@]}"; fi   # the loop above consumed "$@"

work="$out.s"; rm -rf "$work"; mkdir -p "$work"
rm -f "$out.rewrite.tsv" "$out.apptext"
asflags=()
pyopts=()
[ "${REWRITE_KEEP:-0}" = 1 ] && pyopts+=(--keep)
[ -n "${REWRITE_LAYOUT:-}" ] && pyopts+=(--layout "$REWRITE_LAYOUT")
[ "${REWRITE_KEEP:-0}" = 1 ] || case ",$PATTERNS," in *,a1,*) [ -n "$march" ] || { echo "cc-rewrite: a1 needs an explicit -march" >&2; exit 1; }; [[ "$march" == *zba* ]] || asflags=("-march=${march}_zba") ;; esac
objs=(); n=0
for src in "${srcs[@]}"; do
  n=$((n + 1)); base="$n-$(basename "$src" .c)"
  "$REAL_CC" "${cargs[@]}" -S -o "$work/$base.s" "$src"
  mark=(); { [ "${REWRITE_MARK:-0}" = 1 ] || [ "${REWRITE_KEEP:-0}" = 1 ]; } && mark=(--mark "$n")
  "$PY" "$HERE/peephole.py" --patterns "$PATTERNS" --stats "$out.rewrite.tsv" "${mark[@]}" "${pyopts[@]}" "$work/$base.s" "$work/$base.rw.s" 2> "$work/$base.peephole.log"
  "$REAL_CC" "${cargs[@]}" "${asflags[@]}" -c -o "$work/$base.o" "$work/$base.rw.s"
  objs+=("$work/$base.o")
done
"$SIZE" -A "${objs[@]}" | awk '$1 ~ /^\.text(\.|$)/ {s+=$2} END{print s+0}' > "$out.apptext"   # -ffunction-sections: .text.<fn>
exec "$REAL_CC" "${cargs[@]}" -o "$out" "${objs[@]}" "${largs[@]}"
