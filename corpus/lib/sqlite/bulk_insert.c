/* Schema creation and bulk insert of a few thousand rows through a prepared statement,
 * then aggregate checks against totals mirrored in C; UPDATE and DELETE in bulk. */
#include "util.h"
#define N 2500
static int qty[N + 1], cust[N + 1], cents[N + 1];

int main(void) {
  open_db();
  exec("CREATE TABLE orders(id INTEGER PRIMARY KEY, cust INTEGER NOT NULL, item TEXT, qty INTEGER, price REAL, note TEXT)");
  long long sq = 0, sc = 0, scents = 0, slen = 0; int maxq = -1, minq = 1 << 30;
  sqlite3_stmt *ins = prep("INSERT INTO orders(id,cust,item,qty,price,note) VALUES(?,?,?,?,?,?)");
  exec("BEGIN");
  char item[32], note[64];
  for (int i = 1; i <= N; i++) {
    cust[i] = rnd() % 300; qty[i] = 1 + rnd() % 50; cents[i] = 99 + rnd() % 20000;
    int l = snprintf(item, sizeof item, "item-%04u-%c", rnd() % 2000, 'a' + i % 26);
    snprintf(note, sizeof note, "order %d for customer %d qty %d", i, cust[i], qty[i]);
    sqlite3_bind_int(ins, 1, i); sqlite3_bind_int(ins, 2, cust[i]); sqlite3_bind_text(ins, 3, item, -1, SQLITE_TRANSIENT);
    sqlite3_bind_int(ins, 4, qty[i]); sqlite3_bind_double(ins, 5, cents[i] / 100.0);
    if (i % 5) sqlite3_bind_text(ins, 6, note, -1, SQLITE_TRANSIENT); else sqlite3_bind_null(ins, 6);
    step_done(ins);
    sq += qty[i]; sc += cust[i]; scents += cents[i]; slen += l;
    if (qty[i] > maxq) maxq = qty[i]; if (qty[i] < minq) minq = qty[i];
  }
  exec("COMMIT");
  sqlite3_finalize(ins);

  check_int("SELECT count(*) FROM orders", N);
  check_int("SELECT sum(qty) FROM orders", sq);
  check_int("SELECT total(cust) FROM orders", sc);
  check_int("SELECT max(qty) FROM orders", maxq);
  check_int("SELECT min(qty) FROM orders", minq);
  check_int("SELECT CAST(round(sum(price)*100) AS INTEGER) FROM orders", scents);
  check_int("SELECT sum(length(item)) FROM orders", slen);
  check_int("SELECT count(note) FROM orders", N - N / 5);

  /* Per-customer aggregates mirrored in C. */
  static long long cq[300]; static int cn[300]; int distinct = 0;
  for (int i = 1; i <= N; i++) { cq[cust[i]] += qty[i]; cn[cust[i]]++; }
  for (int c = 0; c < 300; c++) distinct += cn[c] > 0;
  check_int("SELECT count(DISTINCT cust) FROM orders", distinct);
  sqlite3_stmt *pc = prep("SELECT cust, sum(qty), count(*) FROM orders GROUP BY cust ORDER BY cust");
  int rows = 0;
  while (sqlite3_step(pc) == SQLITE_ROW) {
    int c = sqlite3_column_int(pc, 0); rows++;
    if (c < 0 || c >= 300 || sqlite3_column_int64(pc, 1) != cq[c] || sqlite3_column_int(pc, 2) != cn[c]) { printf("group mismatch cust %d\n", c); g_fail++; }
  }
  sqlite3_finalize(pc);
  expect(rows == distinct, "group row count");

  /* Bulk update and delete. */
  long long sq2 = 0; int left = 0;
  for (int i = 1; i <= N; i++) { if (cust[i] % 7 == 0) qty[i] += 3; if (i % 10) { sq2 += qty[i]; left++; } }
  exec("UPDATE orders SET qty = qty + 3, note = coalesce(note, '') || ' (bumped)' WHERE cust % 7 = 0");
  exec("DELETE FROM orders WHERE id % 10 = 0");
  check_int("SELECT count(*) FROM orders", left);
  check_int("SELECT sum(qty) FROM orders", sq2);
  check_int("SELECT count(*) FROM orders WHERE note LIKE '%(bumped)'", q_int("SELECT count(*) FROM orders WHERE cust % 7 = 0"));
  exec("CREATE TABLE archive AS SELECT * FROM orders WHERE qty > 25");
  check_int("SELECT count(*) FROM archive", q_int("SELECT count(*) FROM orders WHERE qty > 25"));
  exec("ALTER TABLE archive ADD COLUMN flag INTEGER DEFAULT 7");
  check_int("SELECT sum(flag) FROM archive", 7 * q_int("SELECT count(*) FROM archive"));
  exec("DROP TABLE archive");
  check_int("SELECT count(*) FROM sqlite_schema", 1);
  check_text("PRAGMA integrity_check", "ok");
  return close_db();
}
