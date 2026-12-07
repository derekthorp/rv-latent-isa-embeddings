/* Minimal HTIF console and exit for Spike. tohost/fromhost are 64-bit; on RV32 only the low word is
 * written (the high word stays 0), so the host never sees a torn value. Console output goes through the
 * frontend syscall path: tohost = address of a 64-bit-per-field "magic_mem" block {SYS_write, fd, buf, len}. */
#include <stdint.h>
#include "htif.h"

volatile uint64_t tohost __attribute__((section(".htif"), aligned(8)));
volatile uint64_t fromhost __attribute__((section(".htif"), aligned(8)));

static volatile uint64_t magic_mem[8] __attribute__((aligned(64)));

static void htif_send(uint32_t lo)
{
    volatile uint32_t *th = (volatile uint32_t *)&tohost;
    th[1] = 0;
    th[0] = lo;
}

void htif_exit(int code)
{
    __asm__ volatile ("csrci mstatus, 8");
    for (;;) htif_send(((uint32_t)code << 1) | 1);
}

void htif_write(const char *buf, size_t len)
{
    uint32_t mstatus;
    __asm__ volatile ("csrrci %0, mstatus, 8" : "=r"(mstatus));   /* one request in flight at a time */
    magic_mem[0] = 64;              /* SYS_write */
    magic_mem[1] = 1;               /* stdout */
    magic_mem[2] = (uintptr_t)buf;
    magic_mem[3] = len;
    __sync_synchronize();
    htif_send((uint32_t)(uintptr_t)magic_mem);
    while (fromhost == 0) { }
    fromhost = 0;
    __sync_synchronize();
    __asm__ volatile ("csrs mstatus, %0" :: "r"(mstatus & 8));
}

void htif_puts(const char *s)
{
    size_t n = 0;
    while (s[n]) n++;
    htif_write(s, n);
}

void htif_putu(unsigned long v)
{
    char b[12]; int i = 11; b[i] = 0;
    do { b[--i] = '0' + v % 10; v /= 10; } while (v);
    htif_puts(&b[i]);
}
