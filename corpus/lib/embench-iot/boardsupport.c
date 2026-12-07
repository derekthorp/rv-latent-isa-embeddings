/* Board support for Spike/pk: nothing to initialise, and timing triggers are no-ops
   because dynamic weights come from Spike's commit log, not a timer. */
#include "support.h"
void initialise_board (void) {}
void __attribute__ ((noinline)) __attribute__ ((externally_visible)) start_trigger (void) {}
void __attribute__ ((noinline)) __attribute__ ((externally_visible)) stop_trigger (void) {}
