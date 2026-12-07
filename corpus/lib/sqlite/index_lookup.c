/* Indexed point lookups and range scans with bound parameters, results checked against
 * brute-force answers over the same data held in C arrays. */
#include "util.h"
#define N 1600
static int key[N], wgt[N];
static char val[N][16];

static int cmp_int(const void *a, const void *b) { int x = *(const int *)a, y = *(const int *)b; return (x > y) - (x < y); }

int main(void) {
  open_db();
  exec("CREATE TABLE kv(id INTEGER PRIMARY KEY, k INTEGER, v TEXT, w INTEGER)");
  sqlite3_stmt *ins = prep("INSERT INTO kv(id,k,v,w) VALUES(?1,?2,?3,?4)");
  exec("BEGIN");
  for (int i = 0; i < N; i++) {
    key[i] = rnd() % 100000; wgt[i] = rnd() % 64;
    snprintf(val[i], sizeof val[i], "v%05u", rnd() % 100000);
    sqlite3_bind_int(ins, 1, i); sqlite3_bind_int(ins, 2, key[i]);
    sqlite3_bind_text(ins, 3, val[i], -1, SQLITE_STATIC); sqlite3_bind_int(ins, 4, wgt[i]);
    step_done(ins);
  }
  exec("COMMIT");
  sqlite3_finalize(ins);
  exec("CREATE INDEX kv_k ON kv(k); CREATE INDEX kv_wk ON kv(w, k); CREATE UNIQUE INDEX kv_vid ON kv(v, id)");

  /* Point lookups by k: count and sum of ids having that key. */
  sqlite3_stmt *pt = prep("SELECT count(*), total(id) FROM kv WHERE k = ?");
  for (int t = 0; t < 200; t++) {
    int k = (t & 1) ? key[rnd() % N] : (int)(rnd() % 100000);
    int c = 0; long long s = 0;
    for (int i = 0; i < N; i++) if (key[i] == k) { c++; s += i; }
    sqlite3_bind_int(pt, 1, k);
    if (sqlite3_step(pt) != SQLITE_ROW || sqlite3_column_int(pt, 0) != c || (long long)sqlite3_column_double(pt, 1) != s) { printf("point k=%d\n", k); g_fail++; }
    sqlite3_reset(pt);
  }
  sqlite3_finalize(pt);

  /* Lookups by text through the (v,id) index. */
  sqlite3_stmt *pv = prep("SELECT k, w FROM kv WHERE v = ? ORDER BY id LIMIT 1");
  for (int t = 0; t < 200; t++) {
    int i = rnd() % N, first = i;
    for (int j = 0; j < N; j++) if (!strcmp(val[j], val[i])) { first = j; break; }
    sqlite3_bind_text(pv, 1, val[i], -1, SQLITE_STATIC);
    if (sqlite3_step(pv) != SQLITE_ROW || sqlite3_column_int(pv, 0) != key[first] || sqlite3_column_int(pv, 1) != wgt[first]) { printf("text lookup %s\n", val[i]); g_fail++; }
    sqlite3_reset(pv);
  }
  sqlite3_finalize(pv);

  /* Range scans on k, and on (w, k) composite index. */
  sqlite3_stmt *rg = prep("SELECT count(*), coalesce(sum(w),0) FROM kv WHERE k BETWEEN ?1 AND ?2");
  sqlite3_stmt *rw = prep("SELECT count(*), coalesce(sum(k),0) FROM kv WHERE w = ?1 AND k >= ?2 AND k < ?3");
  for (int t = 0; t < 80; t++) {
    int lo = rnd() % 100000, hi = lo + rnd() % 8000, w = rnd() % 64;
    int c = 0, c2 = 0; long long s = 0, s2 = 0;
    for (int i = 0; i < N; i++) {
      if (key[i] >= lo && key[i] <= hi) { c++; s += wgt[i]; }
      if (wgt[i] == w && key[i] >= lo && key[i] < hi + 20000) { c2++; s2 += key[i]; }
    }
    sqlite3_bind_int(rg, 1, lo); sqlite3_bind_int(rg, 2, hi);
    if (sqlite3_step(rg) != SQLITE_ROW || sqlite3_column_int(rg, 0) != c || sqlite3_column_int64(rg, 1) != s) { printf("range %d..%d\n", lo, hi); g_fail++; }
    sqlite3_reset(rg);
    sqlite3_bind_int(rw, 1, w); sqlite3_bind_int(rw, 2, lo); sqlite3_bind_int(rw, 3, hi + 20000);
    if (sqlite3_step(rw) != SQLITE_ROW || sqlite3_column_int(rw, 0) != c2 || sqlite3_column_int64(rw, 1) != s2) { printf("wrange w=%d\n", w); g_fail++; }
    sqlite3_reset(rw);
  }
  sqlite3_finalize(rg); sqlite3_finalize(rw);

  /* Ordered scan through the index: the n-th smallest key equals a C selection. */
  static int sorted[N]; memcpy(sorted, key, sizeof key);
  qsort(sorted, N, sizeof sorted[0], cmp_int);
  sqlite3_stmt *nth = prep("SELECT k FROM kv ORDER BY k LIMIT 1 OFFSET ?");
  for (int t = 0; t < 20; t++) {
    int o = rnd() % N; sqlite3_bind_int(nth, 1, o);
    if (sqlite3_step(nth) != SQLITE_ROW || sqlite3_column_int(nth, 0) != sorted[o]) { printf("offset %d\n", o); g_fail++; }
    sqlite3_reset(nth);
  }
  sqlite3_finalize(nth);
  check_int("SELECT min(k) FROM kv", sorted[0]);
  check_int("SELECT max(k) FROM kv", sorted[N - 1]);
  check_int("SELECT count(*) FROM kv INDEXED BY kv_wk WHERE w = 5", ({ int c = 0; for (int i = 0; i < N; i++) c += wgt[i] == 5; c; }));
  check_text("PRAGMA integrity_check", "ok");
  return close_db();
}
