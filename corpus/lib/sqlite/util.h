/* Shared self-check helpers for the SQLite corpus programs (header-only, static). */
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include "sqlite3.h"

static int g_fail;
static sqlite3 *g_db;

static void open_db(void) {
  if (sqlite3_open(":memory:", &g_db) != SQLITE_OK) { printf("open failed\n"); exit(2); }
}
static int close_db(void) {
  if (sqlite3_close(g_db) != SQLITE_OK) { printf("close failed\n"); g_fail++; }
  if (g_fail) printf("FAIL: %d checks failed\n", g_fail); else printf("PASS\n");
  return g_fail != 0;
}
static void exec(const char *sql) {
  char *err = 0;
  if (sqlite3_exec(g_db, sql, 0, 0, &err) != SQLITE_OK) {
    printf("exec error: %s\n  in: %.120s\n", err ? err : "?", sql); sqlite3_free(err); g_fail++;
  }
}
/* Execute expecting an error; returns the extended result code. */
static int exec_err(const char *sql) {
  int rc = sqlite3_exec(g_db, sql, 0, 0, 0);
  if (rc == SQLITE_OK) { printf("expected error, got OK: %.120s\n", sql); g_fail++; }
  return sqlite3_extended_errcode(g_db);
}
static sqlite3_stmt *prep(const char *sql) {
  sqlite3_stmt *s = 0;
  if (sqlite3_prepare_v2(g_db, sql, -1, &s, 0) != SQLITE_OK) {
    printf("prepare error: %s\n  in: %.120s\n", sqlite3_errmsg(g_db), sql); g_fail++; exit(3);
  }
  return s;
}
static void step_done(sqlite3_stmt *s) {
  int rc = sqlite3_step(s);
  if (rc != SQLITE_DONE) { printf("step rc=%d: %s\n", rc, sqlite3_errmsg(g_db)); g_fail++; }
  sqlite3_reset(s);
}
static sqlite3_int64 q_int(const char *sql) {
  sqlite3_stmt *s = prep(sql); sqlite3_int64 v = -999999;
  if (sqlite3_step(s) == SQLITE_ROW) v = sqlite3_column_int64(s, 0);
  else { printf("no row: %.120s\n", sql); g_fail++; }
  sqlite3_finalize(s); return v;
}
static char g_txt[4096];
static const char *q_text(const char *sql) {
  sqlite3_stmt *s = prep(sql); g_txt[0] = 0;
  if (sqlite3_step(s) == SQLITE_ROW) {   /* columns joined with '|', NULL as empty, like the sqlite3 shell */
    size_t n = 0;
    for (int i = 0; i < sqlite3_column_count(s) && n < sizeof g_txt; i++) {
      const unsigned char *t = sqlite3_column_text(s, i);
      n += snprintf(g_txt + n, sizeof g_txt - n, "%s%s", i ? "|" : "", t ? (const char *)t : "");
    }
  }   /* no row: empty string, as the shell prints nothing */
  sqlite3_finalize(s); return g_txt;
}
static void check_int(const char *sql, sqlite3_int64 want) {
  sqlite3_int64 got = q_int(sql);
  if (got != want) { printf("MISMATCH %.100s\n  got %lld want %lld\n", sql, (long long)got, (long long)want); g_fail++; }
}
static void check_text(const char *sql, const char *want) {
  const char *got = q_text(sql);
  if (strcmp(got, want)) { printf("MISMATCH %.100s\n  got '%s'\n  want '%s'\n", sql, got, want); g_fail++; }
}
static void expect(int cond, const char *what) {
  if (!cond) { printf("MISMATCH %s\n", what); g_fail++; }
}

/* Deterministic generator for data the harness also mirrors in C. */
static unsigned g_rng = 12345u;
static unsigned rnd(void) { g_rng = g_rng * 1103515245u + 12345u; return g_rng >> 8; }
