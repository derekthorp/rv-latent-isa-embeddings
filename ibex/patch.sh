#!/usr/bin/env bash
# Create the patched Ibex tree for week 6 (rv-latent-isa extensions, docs/isa_ext.md) next to the pinned,
# unmodified checkout: third_party/ibex-xrvlat is a git worktree of third_party/ibex at the same commit
# with ibex/patches/*.patch applied. The unmodified tree stays the baseline (XRVLAT unset in env.sh).
#   ibex/patch.sh           create the worktree and apply the patches (no-op if already applied)
#   REGEN=1 ibex/patch.sh   rewrite ibex/patches/0001-xrvlat.patch from the edited worktree
set -euo pipefail
source "$(dirname "$0")/env.sh"
SRC="$IBEX_SRC_ORIG"; EXT="$REPO_ROOT/third_party/ibex-xrvlat"; PATCHES="$IBEX_DIR/patches"
if [ "${REGEN:-0}" = 1 ]; then
  mkdir -p "$PATCHES"
  git -C "$EXT" diff > "$PATCHES/0001-xrvlat.patch"
  echo "wrote $PATCHES/0001-xrvlat.patch ($(git -C "$EXT" diff --stat | tail -1))"
  exit 0
fi
[ -d "$SRC/.git" ] || { echo "run ibex/setup.sh first: $SRC missing"; exit 1; }
if [ ! -e "$EXT/.git" ]; then
  git -C "$SRC" worktree add -q --detach "$EXT" HEAD
fi
if ! grep -q XrvlatFuse "$EXT/rtl/ibex_pkg.sv"; then
  for p in "$PATCHES"/*.patch; do git -C "$EXT" apply "$p"; done
fi
echo "patched Ibex at $EXT ($(git -C "$EXT" rev-parse --short HEAD) + $(ls "$PATCHES"/*.patch | wc -l | tr -d ' ') patch)"
