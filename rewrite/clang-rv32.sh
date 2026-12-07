#!/usr/bin/env bash
# Week 7 (compiler idiom or ISA gap?): Clang as a drop-in for riscv64-unknown-elf-gcc in the corpus drivers.
# Same target flags, same newlib and libgcc (the project toolchain's rv32imc multilib); only the compiler changes.
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CLANG="${CLANG:-/opt/homebrew/opt/llvm/bin/clang}"
exec "$CLANG" --target=riscv32-unknown-elf --gcc-toolchain="$ROOT/toolchain/rv32imc" \
  --sysroot="$ROOT/toolchain/rv32imc/riscv32-unknown-elf" -Wno-unknown-attributes "$@"
