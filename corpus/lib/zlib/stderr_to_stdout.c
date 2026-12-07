/* Linked into every zlib corpus program. Spike's commit log goes to the host's stderr, which
 * common.sh pipes into counts.awk, and pk forwards the target's fd 2 to that same stream.
 * Pointing the target's stderr at stdout keeps diagnostic prints out of the count tables
 * (they land in the captured .stdout instead). */
#include <stdio.h>
__attribute__((constructor)) static void zlib_corpus_stderr_to_stdout(void) {
    fflush(stderr);
    stderr = stdout;
}
