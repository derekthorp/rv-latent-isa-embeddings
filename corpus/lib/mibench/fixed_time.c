/* MiBench port: deterministic time() for lout (typeset).  Under pk, newlib's time() fails
 * (lout then aborts with "unable to obtain the current time"), and a real clock would make
 * the PostScript output (which embeds the date) differ run to run.  Fixed at 2000-01-01T00:00Z. */
#include <time.h>
time_t time(time_t *t) { time_t v = 946684800; if (t) *t = v; return v; }
