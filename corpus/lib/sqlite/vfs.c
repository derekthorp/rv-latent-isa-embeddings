/* Minimal OS layer for SQLITE_OS_OTHER=1: a VFS that cannot open real files.
 * Only ":memory:" databases (and in-memory temp storage, SQLITE_TEMP_STORE=3) are used,
 * so xOpen is never needed. Randomness and time are fixed for determinism. */
#include <string.h>
#include "sqlite3.h"

static int nofs_open(sqlite3_vfs *v, const char *name, sqlite3_file *f, int flags, int *out) {
  (void)v; (void)name; (void)flags; (void)out; f->pMethods = 0; return SQLITE_CANTOPEN;
}
static int nofs_delete(sqlite3_vfs *v, const char *name, int sync) { (void)v; (void)name; (void)sync; return SQLITE_OK; }
static int nofs_access(sqlite3_vfs *v, const char *name, int flags, int *res) { (void)v; (void)name; (void)flags; *res = 0; return SQLITE_OK; }
static int nofs_fullpath(sqlite3_vfs *v, const char *name, int n, char *out) {
  (void)v; size_t len = strlen(name); if ((int)len >= n) return SQLITE_CANTOPEN;
  memcpy(out, name, len + 1); return SQLITE_OK;
}
static int nofs_random(sqlite3_vfs *v, int n, char *out) {
  (void)v; unsigned x = 0x2545F491u;
  for (int i = 0; i < n; i++) { x ^= x << 13; x ^= x >> 17; x ^= x << 5; out[i] = (char)x; }
  return n;
}
static int nofs_sleep(sqlite3_vfs *v, int us) { (void)v; return us; }
/* 2026-01-01 00:00:00 UTC as a Julian day number. */
static int nofs_time(sqlite3_vfs *v, double *t) { (void)v; *t = 2461041.5; return SQLITE_OK; }
static int nofs_lasterr(sqlite3_vfs *v, int n, char *s) { (void)v; if (n > 0) s[0] = 0; return 0; }

static sqlite3_vfs nofs_vfs = {
  1, sizeof(sqlite3_file), 256, 0, "nofs", 0,
  nofs_open, nofs_delete, nofs_access, nofs_fullpath,
  0, 0, 0, 0,                       /* xDlOpen, xDlError, xDlSym, xDlClose */
  nofs_random, nofs_sleep, nofs_time, nofs_lasterr,
};

int sqlite3_os_init(void) { return sqlite3_vfs_register(&nofs_vfs, 1); }
int sqlite3_os_end(void) { return SQLITE_OK; }
