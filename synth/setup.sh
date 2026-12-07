#!/usr/bin/env bash
# Week 7: tools and inputs for the synthesis flow (synth/run.sh). Idempotent; everything lands in toolchain/
# and third_party/ (both gitignored).
#   yosys, sv2v            Homebrew (macOS) / apt or OSS CAD Suite (Linux); results here: Yosys 0.71, sv2v 0.0.13
#   Nangate45 liberty      OpenROAD-flow-scripts at the commit lowRISC pins (third_party/ibex/nix/syn.nix, tag v3.0)
#   OpenSTA                built from source (no Homebrew formula) with CUDD 3.0.0; needs swig, eigen, Tcl 8.6,
#                          flex, bison, cmake
#   third_party/ibex-xrvlat-a2   the patch as it was before the scaled indexed loads (commit a3814ef), to
#                          separate A2's area from A4's
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$(cd "$HERE/.." && pwd)"; TC="$ROOT/toolchain"
OPENSTA_COMMIT=a0991c6ecd0eaf53e472bf257c079821ae64b547
ORFS_COMMIT=181e9133776117ea1b9f74dbacbfdaadff8c331b
if [ "$(uname)" = Darwin ]; then
  for f in yosys sv2v swig eigen tcl-tk@8 flex bison cmake; do brew list --versions "$f" > /dev/null 2>&1 || brew install "$f"; done
  # An Xcode older than the installed Command Line Tools SDK cannot link (ld: "unknown architecture" in
  # libSystem.tbd); Xcode's own SDK works. Harmless when the default already links.
  if ! echo 'int main(void){return 0;}' | cc -x c - -o /dev/null 2> /dev/null; then
    export SDKROOT=/Applications/Xcode.app/Contents/Developer/Platforms/MacOSX.platform/Developer/SDKs/MacOSX.sdk
  fi
  NPROC=$(sysctl -n hw.ncpu)
else
  NPROC=$(nproc)
fi
LIB="$TC/nangate45/NangateOpenCellLibrary_typical.lib"
if [ ! -s "$LIB" ]; then
  mkdir -p "$(dirname "$LIB")"
  curl -fsSL -o "$LIB" "https://raw.githubusercontent.com/The-OpenROAD-Project/OpenROAD-flow-scripts/$ORFS_COMMIT/flow/platforms/nangate45/lib/NangateOpenCellLibrary_typical.lib"
fi
if [ ! -x "$TC/opensta/bin/sta" ]; then
  [ -d "$TC/cudd-src" ] || git clone -q --depth 1 --branch cudd-3.0.0 https://github.com/ivmai/cudd.git "$TC/cudd-src"
  [ -f "$TC/cudd/lib/libcudd.a" ] || ( cd "$TC/cudd-src" && ./configure --prefix="$TC/cudd" && make -j"$NPROC" && make install ) > "$TC/cudd-build.log" 2>&1
  if [ ! -d "$TC/opensta-src" ]; then
    git clone -q https://github.com/parallaxsw/OpenSTA.git "$TC/opensta-src" && git -C "$TC/opensta-src" checkout -q "$OPENSTA_COMMIT"
  fi
  tcl=(); if [ "$(uname)" = Darwin ]; then
    export PATH="$(brew --prefix bison)/bin:$(brew --prefix flex)/bin:$PATH"
    export CMAKE_INCLUDE_PATH="$(brew --prefix flex)/include" CMAKE_LIBRARY_PATH="$(brew --prefix flex)/lib;$(brew --prefix bison)/lib"
    tcl=(-DTCL_LIBRARY="$(brew --prefix tcl-tk@8)/lib/libtcl8.6.dylib" -DTCL_HEADER="$(brew --prefix tcl-tk@8)/include/tcl-tk/tcl.h")
  fi
  ( mkdir -p "$TC/opensta-src/build" && cd "$TC/opensta-src/build" &&
    cmake .. -DCMAKE_BUILD_TYPE=Release -DCUDD_DIR="$TC/cudd" "${tcl[@]}" -DUSE_TCL_READLINE=OFF -DCMAKE_INSTALL_PREFIX="$TC/opensta" &&
    make -j"$NPROC" && make install ) > "$TC/opensta-build.log" 2>&1
fi
A2="$ROOT/third_party/ibex-xrvlat-a2"
if [ ! -e "$A2/.git" ]; then
  git -C "$ROOT/third_party/ibex" worktree add -q --detach "$A2" HEAD
  git -C "$ROOT" show a3814ef:ibex/patches/0001-xrvlat.patch | git -C "$A2" apply
fi
echo "yosys $(yosys -V | cut -d' ' -f2), sv2v $(sv2v --version | cut -d' ' -f2), liberty $(shasum -a 256 "$LIB" | cut -c1-12), sta $("$TC/opensta/bin/sta" -version 2>/dev/null || echo missing), a2 tree $(git -C "$A2" diff --stat | tail -1)"
