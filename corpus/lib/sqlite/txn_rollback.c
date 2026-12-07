/* Transactions: COMMIT/ROLLBACK, nested SAVEPOINTs, statement rollback on constraint failure,
 * ON CONFLICT policies, foreign keys with cascades, and triggers whose effects roll back too.
 * Every expected value is tracked in C alongside the SQL. */
#include "util.h"
#define ACCTS 200

static long long bal[ACCTS];
static long long total(void) { long long s = 0; for (int i = 0; i < ACCTS; i++) s += bal[i]; return s; }
static void check_balances(const char *where) {
  sqlite3_stmt *s = prep("SELECT id, bal FROM acct ORDER BY id"); int n = 0;
  while (sqlite3_step(s) == SQLITE_ROW) {
    int id = sqlite3_column_int(s, 0);
    if (id != n || sqlite3_column_int64(s, 1) != bal[n]) { printf("balance mismatch at %s: acct %d\n", where, id); g_fail++; break; }
    n++;
  }
  sqlite3_finalize(s);
  if (n != ACCTS) { printf("acct count %d at %s\n", n, where); g_fail++; }
}

int main(void) {
  open_db();
  exec("PRAGMA foreign_keys = ON");
  exec("CREATE TABLE acct(id INTEGER PRIMARY KEY, bal INTEGER NOT NULL CHECK (bal >= 0), owner TEXT UNIQUE);"
       "CREATE TABLE xfer(id INTEGER PRIMARY KEY, src INTEGER REFERENCES acct(id) ON DELETE CASCADE, dst INTEGER REFERENCES acct(id) ON DELETE CASCADE, amt INTEGER);"
       "CREATE TABLE audit(n INTEGER);"
       "INSERT INTO audit VALUES(0);"
       "CREATE TRIGGER xfer_ins AFTER INSERT ON xfer BEGIN"
       "  UPDATE acct SET bal = bal - NEW.amt WHERE id = NEW.src;"
       "  UPDATE acct SET bal = bal + NEW.amt WHERE id = NEW.dst;"
       "  UPDATE audit SET n = n + 1; END;");
  sqlite3_stmt *ins = prep("INSERT INTO acct(id, bal, owner) VALUES(?, ?, ?)");
  char owner[24];
  exec("BEGIN");
  for (int i = 0; i < ACCTS; i++) {
    bal[i] = 1000 + rnd() % 5000; snprintf(owner, sizeof owner, "owner%d", i);
    sqlite3_bind_int(ins, 1, i); sqlite3_bind_int64(ins, 2, bal[i]); sqlite3_bind_text(ins, 3, owner, -1, SQLITE_TRANSIENT);
    step_done(ins);
  }
  exec("COMMIT");
  sqlite3_finalize(ins);
  long long t0 = total();

  /* Transfers through the trigger; a transfer that would overdraw fails the CHECK and the
   * whole statement (including trigger effects) is undone. */
  sqlite3_stmt *xf = prep("INSERT INTO xfer(src, dst, amt) VALUES(?, ?, ?)");
  int ok = 0, rejected = 0, nx = 0;
  for (int round = 0; round < 6; round++) {
    exec("BEGIN");
    for (int k = 0; k < 150; k++) {
      int a = rnd() % ACCTS, b = rnd() % ACCTS, amt = rnd() % 3000;
      sqlite3_bind_int(xf, 1, a); sqlite3_bind_int(xf, 2, b); sqlite3_bind_int(xf, 3, amt);
      int rc = sqlite3_step(xf); sqlite3_reset(xf);
      if (bal[a] - amt >= 0) {
        if (rc != SQLITE_DONE) { printf("xfer rejected unexpectedly rc=%d\n", rc); g_fail++; }
        bal[a] -= amt; bal[b] += amt; ok++;
      } else {
        if (rc != SQLITE_CONSTRAINT) { printf("overdraft accepted rc=%d\n", rc); g_fail++; }
        rejected++;
      }
    }
    if (round % 2) {  /* odd rounds roll back: restore C mirror from the database's committed state */
      exec("ROLLBACK");
      sqlite3_stmt *s = prep("SELECT id, bal FROM acct");
      while (sqlite3_step(s) == SQLITE_ROW) bal[sqlite3_column_int(s, 0)] = sqlite3_column_int64(s, 1);
      sqlite3_finalize(s);
    } else { exec("COMMIT"); nx = ok; }
  }
  sqlite3_finalize(xf);
  (void)rejected;
  check_int("SELECT sum(bal) FROM acct", t0);
  check_int("SELECT n FROM audit", q_int("SELECT count(*) FROM xfer"));
  check_balances("after transfers");

  /* The rollback-restore above trusts the database; independently verify that a rollback is a no-op. */
  long long snap = q_int("SELECT sum(bal * (id + 1)) FROM acct");
  exec("BEGIN; UPDATE acct SET bal = bal * 2; DELETE FROM xfer WHERE amt > 100; INSERT INTO acct VALUES(9999, 1, 'tmp'); ROLLBACK");
  check_int("SELECT sum(bal * (id + 1)) FROM acct", snap);
  check_int("SELECT count(*) FROM acct", ACCTS);

  /* Nested savepoints. */
  exec("SAVEPOINT a; UPDATE acct SET bal = bal + 1 WHERE id < 10;"
       "SAVEPOINT b; UPDATE acct SET bal = bal + 100 WHERE id < 20;"
       "SAVEPOINT c; DELETE FROM acct WHERE id >= 150; ROLLBACK TO c; RELEASE c;"
       "ROLLBACK TO b;"
       "UPDATE acct SET bal = bal + 10 WHERE id >= 190;"
       "RELEASE a");
  for (int i = 0; i < 10; i++) bal[i] += 1;
  for (int i = 190; i < ACCTS; i++) bal[i] += 10;
  check_balances("after savepoints");

  /* ON CONFLICT policies. */
  int e = exec_err("INSERT INTO acct VALUES(5, 10, 'dup-id')");
  expect(e == SQLITE_CONSTRAINT_PRIMARYKEY, "primary key constraint code");
  e = exec_err("INSERT INTO acct VALUES(1000, 10, 'owner3')");
  expect(e == SQLITE_CONSTRAINT_UNIQUE, "unique constraint code");
  e = exec_err("UPDATE acct SET bal = bal - 3000 WHERE id < 50");   /* aborts whole statement */
  expect(e == SQLITE_CONSTRAINT_CHECK, "check constraint code");
  check_balances("after aborted update");
  exec("INSERT OR IGNORE INTO acct VALUES(7, 1, 'ignored')");
  exec("INSERT OR REPLACE INTO acct VALUES(8, 4242, 'owner8')");
  bal[8] = 4242;
  exec("UPDATE OR IGNORE acct SET owner = 'owner11' WHERE id IN (10, 12)");  /* id 10,12 collide: ignored */
  check_text("SELECT owner FROM acct WHERE id = 12", "owner12");
  check_balances("after conflict policies");

  /* INSERT OR ROLLBACK ends the whole transaction. */
  exec("BEGIN; UPDATE acct SET bal = bal + 5 WHERE id = 0");
  exec_err("INSERT OR ROLLBACK INTO acct VALUES(0, 1, 'x')");
  expect(sqlite3_get_autocommit(g_db) == 1, "transaction rolled back by OR ROLLBACK");
  check_balances("after OR ROLLBACK");

  /* Foreign keys: violation rejected, cascade deletes transfers. */
  e = exec_err("INSERT INTO xfer(src, dst, amt) VALUES(5, 12345, 1)");
  expect(e == SQLITE_CONSTRAINT_FOREIGNKEY || e == SQLITE_CONSTRAINT_CHECK, "foreign key constraint");
  long long before = q_int("SELECT count(*) FROM xfer");
  long long gone = q_int("SELECT count(*) FROM xfer WHERE src = 3 OR dst = 3");
  exec("DELETE FROM acct WHERE id = 3");
  check_int("SELECT count(*) FROM xfer", before - gone);
  check_int("SELECT count(*) FROM xfer WHERE src = 3 OR dst = 3", 0);
  expect(nx > 0 && before > 0, "some transfers committed");
  check_text("PRAGMA foreign_key_check", "");
  check_text("PRAGMA integrity_check", "ok");
  return close_db();
}
