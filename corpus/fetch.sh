#!/usr/bin/env bash
# Clone every corpus source listed in corpus/sources.tsv into third_party/
# (shallow, default branch) and record the exact commit in corpus/manifest.tsv.
# Re-running is safe: existing clones are left alone and only re-recorded.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SRC="$ROOT/corpus/sources.tsv"
DST="$ROOT/third_party"
MAN="$ROOT/corpus/manifest.tsv"
mkdir -p "$DST"
printf '# name\trole\turl\tcommit\tfetched_utc\n' > "$MAN"
grep -v '^#' "$SRC" | while IFS=$'\t' read -r name role url notes; do
  [ -z "$name" ] && continue
  if [ ! -d "$DST/$name/.git" ]; then
    echo "== cloning $name"
    git clone --quiet --depth 1 "$url" "$DST/$name"
  else
    echo "== $name already present"
  fi
  commit="$(git -C "$DST/$name" rev-parse HEAD)"
  printf '%s\t%s\t%s\t%s\t%s\n' "$name" "$role" "$url" "$commit" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" >> "$MAN"
done
echo "== manifest written to $MAN"
