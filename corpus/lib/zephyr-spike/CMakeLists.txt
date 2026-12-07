# Out-of-tree Zephyr module (passed via ZEPHYR_EXTRA_MODULES by corpus/lib/zephyr.sh) that lets a
# qemu_riscv32 image terminate under Spike: it defines the HTIF tohost/fromhost symbols and exits
# through tohost when main() returns (via --wrap=main) or, if SPIKE_EXIT_MS is set, after that many
# milliseconds of kernel time (for samples whose main() never returns).
zephyr_library_named(spike_exit)
zephyr_library_sources(spike_exit.c)
zephyr_ld_options(-Wl,--wrap=main)
if(DEFINED SPIKE_EXIT_MS)
  zephyr_library_compile_definitions(SPIKE_EXIT_MS=${SPIKE_EXIT_MS})
endif()
