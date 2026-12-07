/* MiBench port: newlib/pk lack utime, fchmod and fchown.  toast.c calls them only to copy
 * file metadata onto an output file it created; with -c (write to stdout) they are not
 * reached on the measured path.  Stubs report success. */
#include <sys/types.h>
struct utimbuf;
int utime(const char *path, const struct utimbuf *times) { (void)path; (void)times; return 0; }
int fchmod(int fd, mode_t mode) { (void)fd; (void)mode; return 0; }
int fchown(int fd, uid_t uid, gid_t gid) { (void)fd; (void)uid; (void)gid; return 0; }
