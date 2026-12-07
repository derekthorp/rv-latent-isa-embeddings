#!/usr/bin/env bash
# One-time toolchain setup (idempotent; every stage skips what already exists). macOS (Homebrew) and Linux (apt).
#  1. Build dependencies: Homebrew on macOS (plus the riscv-tools bottle, which gives a Spike and a 64-bit pk
#     to bootstrap with); apt on Linux (no bottle, so Spike is built from source in stage 3).
#  2. Project GCC: riscv-gnu-toolchain at GNU_TOOLCHAIN_COMMIT with an rv32imc multilib into toolchain/rv32imc,
#     plus toolchain/rv32imc/bin-compat (riscv64-unknown-elf-* -> riscv32-unknown-elf-*). The Homebrew
#     toolchain only has rv32im/ilp32 libraries, so every program's newlib and libgcc would carry no
#     compressed instructions and the RVC baseline would be wrong (F1). 30-60 min.
#  3. Spike from source at SPIKE_COMMIT into toolchain/spike (Linux; on macOS the Homebrew one is used unless
#     SPIKE_FROM_SOURCE=1). The week-5 custom-extension build goes into toolchain/spike-ext (spike/build.sh).
#  4. A 32-bit proxy kernel from riscv-pk at PK_COMMIT into toolchain/pk32, because the bottled pk is rv64-only
#     and Spike cannot run an rv32 ELF under it. Needs stage 2 (the configure --host compiler).
#  5. Smoke test and corpus/toolchain.txt.
# Everything under toolchain/ is gitignored; re-run this script on a fresh clone.
#   STAGES="deps gcc spike pk record"   subset to run (default: all), e.g. STAGES=spike in a second shell
#   JOBS=N                             parallelism (default: all cores)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
GNU_TOOLCHAIN_COMMIT=33eb59addcd65b8fd71f69fb42ccd2ea31bcbaf1  # riscv-gnu-toolchain 33eb59a (gcc 16.1, newlib); full SHA: git cannot fetch an abbreviated one
PK_COMMIT=9c61d29846d8521d9487a57739330f9682d5b542           # riscv-pk
SPIKE_COMMIT=5ef276637ac0f634753b0973d069c8405d685eb6        # riscv-isa-sim (1.1.1-dev)
STAGES="${STAGES:-deps gcc spike pk record}"
OS="$(uname)"
if [ "$OS" = Darwin ]; then JOBS="${JOBS:-$(sysctl -n hw.ncpu)}"; else JOBS="${JOBS:-$(nproc)}"; fi
has() { case " $STAGES " in *" $1 "*) return 0;; esac; return 1; }
SUDO=""; [ "$(id -u)" = 0 ] || SUDO=sudo
PK32="$ROOT/toolchain/pk32/riscv32-unknown-elf/bin/pk"

# Fetch one pinned commit of a repository into DIR (shallow); no-op if already at that commit.
fetch_pinned() {  # DIR URL COMMIT
  local dir="$1" url="$2" commit="$3"
  if [ ! -d "$dir/.git" ]; then git init -q "$dir"; git -C "$dir" remote add origin "$url"; fi
  if ! git -C "$dir" rev-parse --verify -q "$commit^{commit}" >/dev/null || \
     [ "$(git -C "$dir" rev-parse HEAD 2>/dev/null)" != "$(git -C "$dir" rev-parse "$commit^{commit}" 2>/dev/null)" ]; then
    git -C "$dir" fetch -q --depth 1 origin "$commit"
    git -C "$dir" checkout -q FETCH_HEAD
  fi
}

# --- 1. dependencies -------------------------------------------------------------------------------
if has deps; then
  if [ "$OS" = Darwin ]; then
    brew tap riscv-software-src/riscv
    brew trust riscv-software-src/riscv
    brew install riscv-software-src/riscv/riscv-tools   # spike + 64-bit pk + a bootstrap gcc
    brew install gawk coreutils                          # gawk: fast trace reducer; coreutils: timeout(1)
    brew install gnu-sed make flock texinfo
  else
    $SUDO env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq \
      autoconf automake autotools-dev curl python3 libmpc-dev libmpfr-dev libgmp-dev gawk build-essential \
      bison flex texinfo gperf libtool patchutils bc zlib1g-dev libexpat-dev ninja-build cmake \
      device-tree-compiler libboost-regex-dev libboost-system-dev git zstd
  fi
fi
if [ "$OS" = Darwin ]; then
  export PATH="/opt/homebrew/opt/make/libexec/gnubin:/opt/homebrew/opt/gnu-sed/libexec/gnubin:/opt/homebrew/opt/gawk/libexec/gnubin:/opt/homebrew/opt/flock/bin:/opt/homebrew/opt/texinfo/bin:$PATH"
fi

# --- 2. project GCC --------------------------------------------------------------------------------
# Done when the compiler is installed and, if the source tree is still there, its stage-2 stamp exists (stage 1
# already installs a riscv32-unknown-elf-gcc, so the binary alone does not mean the build finished). Disk: the
# source tree plus build directories need about 15 GB; the build resumes from its stamps after an interruption.
SRC="$ROOT/toolchain/riscv-gnu-toolchain-src"
if has gcc && { [ ! -x "$ROOT/toolchain/rv32imc/bin/riscv32-unknown-elf-gcc" ] || { [ -d "$SRC/stamps" ] && [ ! -f "$SRC/stamps/build-gcc-newlib-stage2" ]; }; }; then
  fetch_pinned "$SRC" https://github.com/riscv-collab/riscv-gnu-toolchain.git "$GNU_TOOLCHAIN_COMMIT"
  ( cd "$SRC" && git submodule update --init --depth 1 binutils gcc newlib && \
    ./configure --prefix="$ROOT/toolchain/rv32imc" --with-arch=rv32imc --with-abi=ilp32 \
      --with-multilib-generator="rv32imc-ilp32--;rv32im-ilp32--" --with-cmodel=medany --disable-gdb && \
    make -j"$JOBS" )
fi
if [ -d "$ROOT/toolchain/rv32imc/bin" ]; then
  mkdir -p "$ROOT/toolchain/rv32imc/bin-compat"
  for f in "$ROOT"/toolchain/rv32imc/bin/riscv32-unknown-elf-*; do
    ln -sf "$f" "$ROOT/toolchain/rv32imc/bin-compat/$(basename "$f" | sed 's/^riscv32-/riscv64-/')"
  done
  export PATH="$ROOT/toolchain/rv32imc/bin-compat:$PATH"
fi

# --- 3. Spike (unpatched reference) ----------------------------------------------------------------
if has spike && [ ! -x "$ROOT/toolchain/spike/bin/spike" ] && { [ "$OS" != Darwin ] || [ "${SPIKE_FROM_SOURCE:-0}" = 1 ]; }; then
  SRC="$ROOT/toolchain/riscv-isa-sim-src"
  fetch_pinned "$SRC" https://github.com/riscv-software-src/riscv-isa-sim.git "$SPIKE_COMMIT"
  git -C "$SRC" submodule update --init --depth 1     # berkeley-softfloat-3
  mkdir -p "$SRC/build"
  ( cd "$SRC/build" && ../configure --prefix="$ROOT/toolchain/spike" && make -j"$JOBS" && make install )
  strip "$ROOT"/toolchain/spike/bin/* "$ROOT"/toolchain/spike/lib/*.so 2>/dev/null || true   # 1.8 GB of debug info otherwise
  rm -rf "$SRC/build"                                                                       # 3.9 GB; the install is what is used
fi
if [ -d "$ROOT/toolchain/spike/bin" ]; then export PATH="$ROOT/toolchain/spike/bin:$PATH"; fi

# --- 4. 32-bit proxy kernel ------------------------------------------------------------------------
if has pk && [ ! -x "$PK32" ]; then
  command -v riscv64-unknown-elf-gcc >/dev/null || { echo "pk32 needs riscv64-unknown-elf-gcc on PATH (stage gcc first)"; exit 1; }
  SRC="$ROOT/toolchain/riscv-pk-src"
  fetch_pinned "$SRC" https://github.com/riscv-software-src/riscv-pk.git "$PK_COMMIT"
  mkdir -p "$SRC/build32"
  ( cd "$SRC/build32" && \
    ../configure --host=riscv64-unknown-elf \
      --with-arch=rv32imac_zicsr_zifencei --with-abi=ilp32 \
      --prefix="$ROOT/toolchain/pk32" && \
    make -j"$JOBS" && make install )
fi

# --- 5. smoke test and record ----------------------------------------------------------------------
if has record; then
  for t in riscv64-unknown-elf-gcc spike; do command -v $t >/dev/null || { echo "missing $t on PATH"; exit 1; }; done
  [ -x "$PK32" ] || { echo "missing $PK32"; exit 1; }
  TMP="$(mktemp -d)"
  cat > "$TMP/hello.c" <<'C'
#include <stdio.h>
int main(void){unsigned a=0;for(unsigned i=0;i<10;i++)a=(a<<2)+i;printf("hello from rv32imc: %u\n",a);return 0;}
C
  riscv64-unknown-elf-gcc -march=rv32imc -mabi=ilp32 -Os -o "$TMP/hello.elf" "$TMP/hello.c"
  spike --isa=rv32imac "$PK32" "$TMP/hello.elf"
  spike --isa=rv32imac --log-commits "$PK32" "$TMP/hello.elf" 2>"$TMP/trace.log" >/dev/null
  echo "trace lines: $(wc -l < "$TMP/trace.log")"
  rm -rf "$TMP"
  {
    echo "# recorded $(date -u +%Y-%m-%dT%H:%M:%SZ) on $OS"
    echo "gcc: $(riscv64-unknown-elf-gcc --version | head -1) at $(command -v riscv64-unknown-elf-gcc)"
    echo "rv32imc multilib dir: $(riscv64-unknown-elf-gcc -march=rv32imc -mabi=ilp32 -print-multi-directory) (project toolchain, riscv-gnu-toolchain $GNU_TOOLCHAIN_COMMIT, --with-multilib-generator=rv32imc-ilp32--;rv32im-ilp32--)"
    echo "spike: $(spike --help 2>&1 | head -1) at $(command -v spike)$( [ -d "$ROOT/toolchain/riscv-isa-sim-src/.git" ] && echo " (riscv-isa-sim $(git -C "$ROOT/toolchain/riscv-isa-sim-src" rev-parse HEAD))")"
    echo "pk32: riscv-pk $(git -C "$ROOT/toolchain/riscv-pk-src" rev-parse HEAD) rv32imac_zicsr_zifencei/ilp32"
    echo "target flags: -march=rv32imc -mabi=ilp32"
    echo "zephyr: Zephyr SDK 1.0.1 gcc 14.3.0, board qemu_riscv32, own libc (unaffected by the toolchain change)"
  } > "$ROOT/corpus/toolchain.txt"
  echo "ok: toolchain recorded in corpus/toolchain.txt"
fi
