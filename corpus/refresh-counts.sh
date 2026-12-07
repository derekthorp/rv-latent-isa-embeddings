#!/usr/bin/env bash
# Recompute the user_insns column of corpus/builds/<lib>.tsv from the pc.tsv count tables.
# Use after a run whose manifest totals are suspect; the count tables are the source of truth.
# Usage: corpus/refresh-counts.sh <lib> [<lib> ...]
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
for lib in "$@"; do
  m="$ROOT/corpus/builds/$lib.tsv"; fixed=0
  awk -F'\t' -v OFS='\t' -v root="$ROOT" '
    NR==1 {print; next}
    $11!="" { f=root"/"$11".pc.tsv"; s=0; n=0
      while((getline l < f)>0){split(l,a,"\t"); s+=a[3]; n++} close(f)
      if(n>0 && s!=$10){ $10=s; fixed++ } }
    {print}
    END { printf "%s: %d rows refreshed\n", FILENAME, fixed > "/dev/stderr" }' "$m" > "$m.tmp" && mv "$m.tmp" "$m"
done
