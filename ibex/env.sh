# Sourced by the ibex/ scripts. Paths are derived from this file's location. macOS and Linux.
IBEX_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$IBEX_DIR/.." && pwd)"
IBEX_SRC="$REPO_ROOT/third_party/ibex"
COREMARK_SRC="$REPO_ROOT/third_party/coremark"
BUILD="$IBEX_DIR/build"
if [ "$(uname)" = Darwin ]; then NPROC="$(sysctl -n hw.ncpu)"; else NPROC="$(nproc)"; fi

# Ibex configuration: the named "small" config from ibex_configs.yaml (2-stage, RV32IMC,
# RV32M fast multi-cycle multiplier, no B, no PMP, no ICache). IBEX_CONFIG overrides.
IBEX_CONFIG="${IBEX_CONFIG:-small}"
SIM_BUILD="$BUILD/sim-$IBEX_CONFIG"

# rv-latent-isa RTL (week 6): XRVLAT unset = unmodified Ibex in third_party/ibex. XRVLAT=N builds the
# patched tree third_party/ibex-xrvlat (ibex/patch.sh) with --Xrvlat=N, a mask of 1 Zba sh{1,2,3}add,
# 2 custom-0 lw.idx/lbu.idx, 4 decoder fusion; XRVLAT=0 is the patched tree with everything off.
XRVLAT="${XRVLAT:-}"
IBEX_SRC_ORIG="$IBEX_SRC"
if [ -n "$XRVLAT" ]; then
  IBEX_SRC="$REPO_ROOT/third_party/ibex-xrvlat"
  SIM_BUILD="$BUILD/sim-$IBEX_CONFIG-x$XRVLAT"
fi
# Compressed set (after week 6): IBEX_ZC=ZcaZcbZcmp (or ZcaZcmp, ZcaZcb) replaces the config's RV32ZC
# (small: Zca only), Ibex's own Zcb/Zcmp support; the build and run directories get a -zc<set> suffix.
IBEX_ZC="${IBEX_ZC:-}"
[ -n "$IBEX_ZC" ] && SIM_BUILD="$SIM_BUILD-$IBEX_ZC"
# Pipeline depth (week 7, cost model): IBEX_WB=1 adds Ibex's writeback stage (3-stage pipeline, loads retire
# in one cycle unless the next instruction needs the data) to the named config, everything else unchanged.
# Decoder fusion (XRVLAT bit 4) is built for the 2-stage pipeline only; bits 1 and 2 work on both.
IBEX_WB="${IBEX_WB:-}"
[ -n "$IBEX_WB" ] && SIM_BUILD="$SIM_BUILD-wb"
SIM_BIN="$SIM_BUILD/lowrisc_ibex_ibex_simple_system_0/sim-verilator/Vibex_simple_system"

# Verilator: the version Ibex CI pins (ci/vars.env: v4.210), built from source into toolchain/.
# VERILATOR_BIN=/opt/homebrew/bin overrides (Homebrew 5.x needs -Wno-fatal, see README).
VERILATOR_BIN="${VERILATOR_BIN:-$REPO_ROOT/toolchain/verilator/v4.210/bin}"

# Python deps for FuseSoC / Edalize live in their own venv.
IBEX_VENV="$REPO_ROOT/toolchain/ibex-venv"

# Our RISC-V toolchain and target flags: the corpus's rv32imc plus Zicsr, which GCC 14+ requires
# for the csrr/csrw in the simple-system runtime (same precedent as corpus/lib/freertos-kernel.sh;
# Zicsr changes no compiler code generation, only lets the assembler accept CSR instructions).
RV_BIN="$REPO_ROOT/toolchain/rv32imc/bin"
RV_PREFIX="$RV_BIN/riscv32-unknown-elf-"
RV_ARCH="-march=rv32imc_zicsr -mabi=ilp32"

if [ "$(uname)" = Darwin ]; then
  # libelf (Homebrew) for the simulator's ELF loader: macOS has no system libelf. Linux uses libelf-dev.
  export CPATH="/opt/homebrew/include/libelf:/opt/homebrew/include${CPATH:+:$CPATH}"
  export LIBRARY_PATH="/opt/homebrew/lib${LIBRARY_PATH:+:$LIBRARY_PATH}"
  # macOS ar lacks @response files, which Verilator 4.210's verilated.mk uses (see tools/ar).
  # A variable in MAKEFLAGS acts as a command-line override in every sub-make.
  export MAKEFLAGS="AR=$IBEX_DIR/tools/ar${MAKEFLAGS:+ $MAKEFLAGS}"
  # An Xcode older than the Command Line Tools SDK cannot link host programs (ld: "unknown architecture" in
  # libSystem.tbd, seen after the macOS 27.2 update); Xcode's own SDK works. Only applied when the default fails.
  if [ -z "${SDKROOT:-}" ] && ! echo 'int main(void){return 0;}' | cc -x c - -o /dev/null 2> /dev/null; then
    xsdk=/Applications/Xcode.app/Contents/Developer/Platforms/MacOSX.platform/Developer/SDKs/MacOSX.sdk
    [ -d "$xsdk" ] && export SDKROOT="$xsdk"
  fi
fi
export PATH="$VERILATOR_BIN:$IBEX_VENV/bin:$PATH"
