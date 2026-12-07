/* Prepared-statement reuse: one set of statements stepped thousands of times with bound
 * integers, doubles, text, blobs and NULLs (named and numbered parameters), UPSERT, column
 * type introspection, and application-defined scalar/aggregate functions and a collation.
 * A C mirror of the key-value store is compared against a full scan at the end. */
#include "util.h"
#define KEYS 1024
#define OPS 12000

static struct { int live; int type; long long i; double d; char t[24]; unsigned char b[16]; int blen; int hits; } mir[KEYS];

/* checksum(blob_or_text): FNV-1a over the bytes */
static void fn_fnv(sqlite3_context *c, int n, sqlite3_value **v) {
  (void)n; const unsigned char *p = sqlite3_value_blob(v[0]); int len = sqlite3_value_bytes(v[0]);
  unsigned h = 2166136261u; for (int i = 0; i < len; i++) { h ^= p[i]; h *= 16777619u; }
  sqlite3_result_int64(c, h);
}
static unsigned fnv(const void *p, int len) { const unsigned char *q = p; unsigned h = 2166136261u; for (int i = 0; i < len; i++) { h ^= q[i]; h *= 16777619u; } return h; }
/* xorsum(int) aggregate */
static void agg_step(sqlite3_context *c, int n, sqlite3_value **v) {
  (void)n; long long *acc = sqlite3_aggregate_context(c, sizeof *acc);
  if (acc && sqlite3_value_type(v[0]) != SQLITE_NULL) *acc ^= sqlite3_value_int64(v[0]) * 2654435761LL;
}
static void agg_final(sqlite3_context *c) { long long *acc = sqlite3_aggregate_context(c, 0); sqlite3_result_int64(c, acc ? *acc : 0); }
/* REVDIGIT collation: compare strings by reversed byte order */
static int coll_rev(void *u, int la, const void *a, int lb, const void *b) {
  (void)u; const unsigned char *x = a, *y = b; int i = la - 1, j = lb - 1;
  while (i >= 0 && j >= 0) { if (x[i] != y[j]) return x[i] - y[j]; i--; j--; }
  return (i >= 0) - (j >= 0);
}

int main(void) {
  open_db();
  sqlite3_create_function(g_db, "fnv", 1, SQLITE_UTF8 | SQLITE_DETERMINISTIC, 0, fn_fnv, 0, 0);
  sqlite3_create_function(g_db, "xorsum", 1, SQLITE_UTF8, 0, 0, agg_step, agg_final);
  sqlite3_create_collation(g_db, "REVDIGIT", SQLITE_UTF8, 0, coll_rev);
  exec("CREATE TABLE kv(k INTEGER PRIMARY KEY, v ANY, hits INTEGER NOT NULL DEFAULT 0) STRICT");
  sqlite3_stmt *up = prep("INSERT INTO kv(k, v) VALUES(:key, :val) ON CONFLICT(k) DO UPDATE SET v = excluded.v, hits = hits + 1");
  sqlite3_stmt *del = prep("DELETE FROM kv WHERE k = ?1");
  sqlite3_stmt *get = prep("SELECT v, typeof(v), hits FROM kv WHERE k = ?1");
  int ik = sqlite3_bind_parameter_index(up, ":key"), iv = sqlite3_bind_parameter_index(up, ":val");
  expect(ik == 1 && iv == 2 && sqlite3_bind_parameter_count(up) == 2, "named parameter indexes");
  int gets = 0, deletes = 0;
  exec("BEGIN");
  for (int op = 0; op < OPS; op++) {
    int k = rnd() % KEYS, what = rnd() % 10;
    if (what < 6) {          /* upsert with a value of a random type */
      int ty = rnd() % 5;
      sqlite3_bind_int(up, ik, k);
      mir[k].hits = mir[k].live ? mir[k].hits + 1 : 0; mir[k].live = 1; mir[k].type = ty;
      switch (ty) {
        case 0: mir[k].i = (long long)rnd() * 1000003LL - 5000000000LL; sqlite3_bind_int64(up, iv, mir[k].i); break;
        case 1: mir[k].d = (int)(rnd() % 100000) / 64.0 - 700.0; sqlite3_bind_double(up, iv, mir[k].d); break;
        case 2: snprintf(mir[k].t, sizeof mir[k].t, "s%u-%d", rnd() % 99999, k); sqlite3_bind_text(up, iv, mir[k].t, -1, SQLITE_STATIC); break;
        case 3: mir[k].blen = 1 + rnd() % 16; for (int j = 0; j < mir[k].blen; j++) mir[k].b[j] = rnd(); sqlite3_bind_blob(up, iv, mir[k].b, mir[k].blen, SQLITE_STATIC); break;
        default: sqlite3_bind_null(up, iv); break;
      }
      step_done(up);
      expect(sqlite3_changes(g_db) == 1, "upsert changes");
    } else if (what < 8) {   /* point read */
      sqlite3_bind_int(get, 1, k); int rc = sqlite3_step(get); gets++;
      if (!mir[k].live) { if (rc != SQLITE_DONE) { printf("ghost key %d\n", k); g_fail++; } }
      else if (rc != SQLITE_ROW || sqlite3_column_int(get, 2) != mir[k].hits) { printf("get %d rc=%d\n", k, rc); g_fail++; }
      else {
        int ct = sqlite3_column_type(get, 0), bad = 0;
        static const int want_t[] = { SQLITE_INTEGER, SQLITE_FLOAT, SQLITE_TEXT, SQLITE_BLOB, SQLITE_NULL };
        static const char *want_n[] = { "integer", "real", "text", "blob", "null" };
        if (ct != want_t[mir[k].type] || strcmp((const char *)sqlite3_column_text(get, 1), want_n[mir[k].type])) bad = 1;
        else switch (mir[k].type) {
          case 0: bad = sqlite3_column_int64(get, 0) != mir[k].i; break;
          case 1: bad = sqlite3_column_double(get, 0) != mir[k].d; break;
          case 2: bad = strcmp((const char *)sqlite3_column_text(get, 0), mir[k].t) != 0; break;
          case 3: bad = sqlite3_column_bytes(get, 0) != mir[k].blen || memcmp(sqlite3_column_blob(get, 0), mir[k].b, mir[k].blen); break;
        }
        if (bad) { printf("value mismatch key %d type %d\n", k, mir[k].type); g_fail++; }
      }
      sqlite3_reset(get);
    } else {                 /* delete */
      sqlite3_bind_int(del, 1, k); step_done(del); deletes++;
      expect(sqlite3_changes(g_db) == mir[k].live, "delete changes");
      mir[k].live = 0;
    }
    if (op % 500 == 499) { exec("COMMIT"); exec("BEGIN"); }
  }
  exec("COMMIT");
  sqlite3_finalize(up); sqlite3_finalize(del); sqlite3_finalize(get);

  /* Whole-table comparison and app-defined functions over it. */
  int live = 0, ntext = 0; long long hits = 0; unsigned blobsum = 0;
  for (int k = 0; k < KEYS; k++) if (mir[k].live) {
    live++; hits += mir[k].hits;
    if (mir[k].type == 3) blobsum += fnv(mir[k].b, mir[k].blen);
    if (mir[k].type == 2) ntext++;
  }
  check_int("SELECT count(*) FROM kv", live);
  check_int("SELECT sum(hits) FROM kv", hits);
  check_int("SELECT sum(fnv(v)) & 0xffffffff FROM kv WHERE typeof(v) = 'blob'", blobsum);
  long long xs = 0; for (int k = 0; k < KEYS; k++) if (mir[k].live) xs ^= (long long)k * 2654435761LL;
  check_int("SELECT xorsum(k) FROM kv", xs);
  check_int("SELECT count(*) FROM kv WHERE typeof(v) = 'text'", ntext);
  /* Collation: the text row ordered last under REVDIGIT has the largest reversed string. */
  int best = -1;
  for (int k = 0; k < KEYS; k++) if (mir[k].live && mir[k].type == 2) {
    if (best < 0) { best = k; continue; }
    const char *a = mir[k].t, *b = mir[best].t;
    int c = coll_rev(0, strlen(a), a, strlen(b), b);
    if (c > 0 || (c == 0 && k > best)) best = k;
  }
  if (best >= 0) check_int("SELECT k FROM kv WHERE typeof(v) = 'text' ORDER BY v COLLATE REVDIGIT DESC, k DESC LIMIT 1", best);
  /* last_insert_rowid and a STRICT type error. */
  exec("INSERT INTO kv(k, v) VALUES(100000, 'tail')");
  expect(sqlite3_last_insert_rowid(g_db) == 100000, "last_insert_rowid");
  exec_err("INSERT INTO kv(k, v, hits) VALUES(100001, 1, 'not-an-int')");
  check_text("PRAGMA integrity_check", "ok");
  expect(gets > 0 && deletes > 0, "op mix");
  return close_db();
}
