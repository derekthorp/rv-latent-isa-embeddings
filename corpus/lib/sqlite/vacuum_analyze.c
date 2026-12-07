/* Storage maintenance on an in-memory database: delete-heavy churn, freelist accounting,
 * VACUUM, incremental auto-vacuum, VACUUM INTO a memdb
 * snapshot that is then ATTACHed, ANALYZE and the planner's use of sqlite_stat1, and
 * REINDEX / integrity_check. Content checksums must survive every step. */
#include "util.h"

static long long content(const char *schema) {
  char sql[256];
  snprintf(sql, sizeof sql, "SELECT sum(id * 31 + length(body) * 7 + grp) + count(*) FROM %s.item", schema);
  return q_int(sql);
}

int main(void) {
  sqlite3_config(SQLITE_CONFIG_URI, 1);
  open_db();
  exec("PRAGMA page_size = 4096; PRAGMA auto_vacuum = NONE");
  exec("CREATE TABLE item(id INTEGER PRIMARY KEY, grp INTEGER, body TEXT);"
       "CREATE INDEX item_grp ON item(grp); CREATE INDEX item_body ON item(body, grp);"
       "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c WHERE x<700)"
       "  INSERT INTO item SELECT x, (x*x) % 37, printf('%.*c%d', 20 + x % 60, 'b', x) FROM c");
  long long pages0 = q_int("PRAGMA page_count");
  exec("DELETE FROM item WHERE id % 3 <> 0 OR grp > 30");
  long long sum1 = content("main"), n1 = q_int("SELECT count(*) FROM item");
  long long free1 = q_int("PRAGMA freelist_count");
  expect(free1 > pages0 / 3, "deletes freed pages");
  exec("VACUUM");
  long long pages2 = q_int("PRAGMA page_count");
  check_int("PRAGMA freelist_count", 0);
  expect(pages2 <= pages0 - free1, "vacuum shrank the database");
  check_int("SELECT count(*) FROM item", n1);
  expect(content("main") == sum1, "content after VACUUM");

  check_text("PRAGMA integrity_check", "ok");

  /* Incremental auto-vacuum: switch mode (needs VACUUM), free pages, reclaim a few at a time. */
  exec("PRAGMA auto_vacuum = INCREMENTAL; VACUUM");
  check_int("PRAGMA auto_vacuum", 2);
  exec("INSERT INTO item SELECT id + 100000, grp, upper(body) || body FROM item");
  long long sum2 = content("main");
  exec("DELETE FROM item WHERE id BETWEEN 100000 AND 100600");
  long long f = q_int("PRAGMA freelist_count");
  if (f < 5) { printf("freelist after delete: %lld\n", f); g_fail++; }
  exec("PRAGMA incremental_vacuum(2)");
  check_int("PRAGMA freelist_count", f - 2);
  exec("PRAGMA incremental_vacuum");
  check_int("PRAGMA freelist_count", 0);
  check_int("SELECT count(*) FROM item WHERE id BETWEEN 100000 AND 100600", 0);
  expect(content("main") < sum2, "rows deleted");
  long long sum3 = content("main");

  /* VACUUM INTO an in-memory (memdb) snapshot and read it back through ATTACH. */
  exec("ATTACH 'file:/snap.db?vfs=memdb' AS snap");   /* attach first: keeps the shared memdb alive */
  exec("VACUUM INTO 'file:/snap.db?vfs=memdb'");
  expect(content("snap") == sum3, "snapshot content");
  check_int("SELECT count(*) FROM (SELECT * FROM main.item EXCEPT SELECT * FROM snap.item)", 0);
  check_int("SELECT count(*) FROM snap.sqlite_schema WHERE type = 'index'", 2);
  exec("UPDATE snap.item SET grp = grp + 1");
  expect(content("snap") == sum3 + q_int("SELECT count(*) FROM item"), "snapshot is independent");
  exec("DETACH snap");

  /* ANALYZE populates sqlite_stat1; the planner then prefers the selective index. */
  exec("ANALYZE");
  check_int("SELECT count(*) FROM sqlite_stat1 WHERE tbl = 'item'", 2);
  check_text("SELECT stat FROM sqlite_stat1 WHERE idx = 'item_grp'",
             q_text("SELECT count(*) || ' ' || ((count(*) + count(DISTINCT grp) - 1) / count(DISTINCT grp)) FROM item"));
  sqlite3_stmt *eqp = prep("EXPLAIN QUERY PLAN SELECT * FROM item WHERE grp = 5 AND body > 'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb'");
  int uses_index = 0;
  while (sqlite3_step(eqp) == SQLITE_ROW) uses_index |= strstr((const char *)sqlite3_column_text(eqp, 3), "USING INDEX") != 0;
  sqlite3_finalize(eqp);
  expect(uses_index, "planner uses an index after ANALYZE");
  exec("DELETE FROM sqlite_stat1; ANALYZE item; REINDEX; PRAGMA optimize");
  check_int("SELECT count(*) FROM sqlite_stat1", 2);
  check_text("PRAGMA integrity_check", "ok");
  check_text("PRAGMA quick_check", "ok");
  expect(content("main") == sum3, "content at end");
  return close_db();
}
