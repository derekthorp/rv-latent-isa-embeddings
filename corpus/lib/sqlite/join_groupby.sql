CREATE TABLE region(rid INTEGER PRIMARY KEY, rname TEXT);
CREATE TABLE customer(cid INTEGER PRIMARY KEY, name TEXT, rid INTEGER REFERENCES region);
CREATE TABLE product(pid INTEGER PRIMARY KEY, pname TEXT, cat TEXT, price INTEGER);
CREATE TABLE sale(sid INTEGER PRIMARY KEY, cid INTEGER, pid INTEGER, qty INTEGER, day INTEGER);
CREATE INDEX sale_cid ON sale(cid);
CREATE INDEX sale_pid ON sale(pid);
INSERT INTO region VALUES(1,'north'),(2,'south'),(3,'east'),(4,'west'),(5,'central');
WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c WHERE x<200)
  INSERT INTO customer SELECT x, 'cust' || x, 1 + (x*7) % 5 FROM c;
WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c WHERE x<80)
  INSERT INTO product SELECT x, 'prod' || x, char(65 + x % 6), 100 + (x*37) % 900 FROM c;
WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c WHERE x<1200)
  INSERT INTO sale SELECT x, 1 + (x*7919) % 200, 1 + (x*x*7 + x*3) % 79, 1 + (x*x*13 / 7) % 9, (x*13) % 365 FROM c;
