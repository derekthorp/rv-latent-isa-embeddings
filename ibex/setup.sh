#!/usr/bin/env bash
# One-time setup for the Ibex simple-system flow (idempotent; skips what already exists). macOS and Linux.
#   - clones lowRISC Ibex into third_party/ibex at the pinned commit (IBEX_COMMIT below)
#   - macOS/Homebrew: libelf (simulator ELF loader), autoconf + bison (to build Verilator), verilator
#     (5.x, kept only for comparison; Ibex's -Wall build fails on it, see README)
#   - Linux/apt: libelf-dev, autoconf, bison, flex, libfl-dev, help2man, perl (Verilator's build inputs)
#   - builds Verilator v4.210 (the version Ibex CI pins in ci/vars.env) into toolchain/verilator/
#   - creates toolchain/ibex-venv with Ibex's python-requirements.txt (fusesoc 2.4.3, edalize)
set -euo pipefail
source "$(dirname "$0")/env.sh"
IBEX_COMMIT=c0c07085791e4d16a0f2d9a753b2fb79d72e5ffa
VERILATOR_TAG=v4.210

if [ ! -d "$IBEX_SRC/.git" ]; then
  git init -q "$IBEX_SRC"
  git -C "$IBEX_SRC" remote add origin https://github.com/lowRISC/ibex.git
fi
if [ "$(git -C "$IBEX_SRC" rev-parse HEAD 2>/dev/null)" != "$IBEX_COMMIT" ]; then
  git -C "$IBEX_SRC" fetch -q --depth 1 origin "$IBEX_COMMIT"
  git -C "$IBEX_SRC" checkout -q FETCH_HEAD
fi

if [ "$(uname)" = Darwin ]; then
  brew list libelf >/dev/null 2>&1 || brew install libelf
  brew list autoconf >/dev/null 2>&1 || brew install autoconf
  brew list bison >/dev/null 2>&1 || brew install bison
  brew list verilator >/dev/null 2>&1 || brew install verilator
  BISON_PATH="$(brew --prefix bison)/bin"
else
  SUDO=""; [ "$(id -u)" = 0 ] || SUDO=sudo
  $SUDO env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq \
    libelf-dev autoconf bison flex libfl-dev help2man perl python3-venv build-essential git
  BISON_PATH="/usr/bin"
fi

if [ ! -x "$VERILATOR_BIN/verilator" ]; then
  SRC="$REPO_ROOT/toolchain/verilator-src/$VERILATOR_TAG"
  [ -d "$SRC" ] || git clone -q --depth 1 --branch "$VERILATOR_TAG" \
    https://github.com/verilator/verilator.git "$SRC"
  ( cd "$SRC" && unset VERILATOR_ROOT && export PATH="$BISON_PATH:$PATH" \
    && autoconf && ./configure --prefix="$REPO_ROOT/toolchain/verilator/$VERILATOR_TAG" \
    && make -j"$NPROC" && make install )
fi
"$VERILATOR_BIN/verilator" --version

if [ ! -x "$IBEX_VENV/bin/fusesoc" ]; then
  python3 -m venv "$IBEX_VENV"
  "$IBEX_VENV/bin/pip" install -q -U pip
  "$IBEX_VENV/bin/pip" install -q -r "$IBEX_SRC/python-requirements.txt"
fi
"$IBEX_VENV/bin/fusesoc" --version
