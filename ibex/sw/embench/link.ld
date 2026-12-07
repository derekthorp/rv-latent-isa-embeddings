/* Embench-IoT on the Ibex simple system (week 6). Ibex's examples/sw/simple_system/common/link.ld memory
   map (code and data from 0x100000, stack at the top of the 1 MB SRAM's first 224 kB) with the data
   layout and __global_pointer$ of binutils' default RISC-V script, so the linker relaxes the same
   data accesses to gp-relative as in the corpus builds under pk. */
OUTPUT_ARCH(riscv)
MEMORY
{
    ram   : ORIGIN = 0x00100000, LENGTH = 0x30000   /* 192 kB */
    stack : ORIGIN = 0x00130000, LENGTH = 0x8000    /* 32 kB */
}
_stack_start = ORIGIN(stack) + LENGTH(stack);
_entry_point = _vectors_start + 0x80;
ENTRY(_entry_point)
tohost   = 0x20008;            /* SIM_CTRL_CTRL, as in Ibex's script (Spike's stop address) */
fromhost = _stack_start + 0x10;

SECTIONS
{
    .vectors : { . = ALIGN(4); _vectors_start = .; KEEP(*(.vectors)) } > ram
    .text    : { . = ALIGN(4); *(.text.crt0) *(.text) *(.text.*) } > ram
    .rodata  : { . = ALIGN(4); *(.rodata) *(.rodata.*) } > ram
    .data    : { . = ALIGN(4); __DATA_BEGIN__ = .; *(.data) *(.data.*) } > ram
    .sdata   : {
        __SDATA_BEGIN__ = .;
        *(.srodata.cst16) *(.srodata.cst8) *(.srodata.cst4) *(.srodata.cst2) *(.srodata .srodata.*)
        *(.sdata .sdata.*)
    } > ram
    .bss (NOLOAD) : {
        . = ALIGN(4);
        _bss_start = .;
        *(.sbss .sbss.*) *(.scommon)
        *(.bss .bss.*) *(COMMON)
        . = ALIGN(4);
        _bss_end = .;
        __BSS_END__ = .;
    } > ram
    __global_pointer$ = MIN(__SDATA_BEGIN__ + 0x800, MAX(__DATA_BEGIN__ + 0x800, __BSS_END__ - 0x800));
    _end = .;
    end = .;
}
