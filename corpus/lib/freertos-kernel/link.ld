/* Single RAM region at Spike's default DRAM base. HTIF mailboxes live in their own section. */
OUTPUT_ARCH("riscv")
ENTRY(_start)
MEMORY { RAM (rwx) : ORIGIN = 0x80000000, LENGTH = 16M }
SECTIONS
{
  .text : {
    *(.text.init)
    *(.text .text.*)
  } > RAM
  .rodata : { *(.rodata .rodata.* .srodata .srodata.*) } > RAM
  . = ALIGN(64);
  .htif : { *(.htif) } > RAM
  .data : {
    *(.data .data.*)
    . = ALIGN(8);
    __global_pointer$ = . + 0x800;
    *(.sdata .sdata.*)
  } > RAM
  .bss (NOLOAD) : {
    . = ALIGN(4);
    __bss_start = .;
    *(.sbss .sbss.*)
    *(.bss .bss.*)
    *(COMMON)
    . = ALIGN(4);
    __bss_end = .;
  } > RAM
  . = ALIGN(16);
  . = . + 0x2000;                    /* 8 KiB main stack, reused as the ISR stack once tasks run */
  __stack_top = .;
  __freertos_irq_stack_top = .;
  _end = .;
}
