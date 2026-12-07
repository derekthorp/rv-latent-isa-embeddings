/* Embench-IoT board support for the Ibex simple system (week 6 harness).

   start_trigger zeroes and enables every counter, stop_trigger inhibits them and snapshots them, so the
   numbers cover exactly benchmark() (plus the two trigger calls, a constant handful of instructions).
   After main returns, embench_report prints one line on the simple system's output (0x20000):

     EMBENCH rc=<main's return> mcycle=<n> minstret=<n> hpm3=<n> ... hpm13=<n>

   rc 0 means verify_benchmark() accepted the result. hpm3..hpm12 are Ibex's fixed events (LSU wait,
   fetch wait, loads, stores, jumps, branches, taken branches, compressed, mul wait, div wait);
   hpm13 is the rv-latent-isa fused-pair counter, present when the model has MHPMCounterNum >= 11
   (it reads 0 otherwise). minstret counts retirements, so a fused pair counts once.

   Compiled with -march=rv32imc_zicsr into libembibex.a; the benchmark itself keeps the corpus flags. */
#include <stdint.h>

#define SIM_OUT (*(volatile uint32_t *)0x20000)

static uint32_t c_cycle, c_instret, c_hpm[14];

void initialise_board(void) {}

void __attribute__((noinline)) __attribute__((externally_visible)) start_trigger(void) {
  __asm__ volatile("li t0, -1\n csrw mcountinhibit, t0" ::: "t0");
  __asm__ volatile("csrw mcycle, zero\n csrw mcycleh, zero\n csrw minstret, zero\n csrw minstreth, zero");
  __asm__ volatile("csrw mhpmcounter3, zero\n csrw mhpmcounter4, zero\n csrw mhpmcounter5, zero\n"
                   "csrw mhpmcounter6, zero\n csrw mhpmcounter7, zero\n csrw mhpmcounter8, zero\n"
                   "csrw mhpmcounter9, zero\n csrw mhpmcounter10, zero\n csrw mhpmcounter11, zero\n"
                   "csrw mhpmcounter12, zero\n csrw mhpmcounter13, zero");
  __asm__ volatile("csrw mcountinhibit, zero");
}

#define RD(n) ({ uint32_t v; __asm__ volatile("csrr %0, " #n : "=r"(v)); v; })

void __attribute__((noinline)) __attribute__((externally_visible)) stop_trigger(void) {
  __asm__ volatile("li t0, -1\n csrw mcountinhibit, t0" ::: "t0");
  c_cycle = RD(mcycle);
  c_instret = RD(minstret);
  c_hpm[3] = RD(mhpmcounter3);   c_hpm[4] = RD(mhpmcounter4);   c_hpm[5] = RD(mhpmcounter5);
  c_hpm[6] = RD(mhpmcounter6);   c_hpm[7] = RD(mhpmcounter7);   c_hpm[8] = RD(mhpmcounter8);
  c_hpm[9] = RD(mhpmcounter9);   c_hpm[10] = RD(mhpmcounter10); c_hpm[11] = RD(mhpmcounter11);
  c_hpm[12] = RD(mhpmcounter12); c_hpm[13] = RD(mhpmcounter13);
}

static void puts_(const char *s) { while (*s) SIM_OUT = (uint8_t)*s++; }

static void putu(uint32_t v) {
  char b[11]; int i = 10; b[i] = 0;
  do { b[--i] = (char)('0' + v % 10); v /= 10; } while (v);
  puts_(b + i);
}

static void puth(uint32_t v) {
  puts_("0x");
  for (int i = 28; i >= 0; i -= 4) SIM_OUT = (uint8_t)"0123456789abcdef"[(v >> i) & 15];
}

void embench_report(int rc) {
  puts_("EMBENCH rc="); putu((uint32_t)rc);
  puts_(" mcycle="); putu(c_cycle);
  puts_(" minstret="); putu(c_instret);
  for (int i = 3; i <= 13; i++) { puts_(" hpm"); putu((uint32_t)i); SIM_OUT = '='; putu(c_hpm[i]); }
  SIM_OUT = '\n';
}

void sim_halt_now(void);

void embench_trap(uint32_t mcause, uint32_t mepc, uint32_t mtval) {
  puts_("EMBENCH TRAP mcause="); puth(mcause);
  puts_(" mepc="); puth(mepc);
  puts_(" mtval="); puth(mtval);
  SIM_OUT = '\n';
  sim_halt_now();
}
