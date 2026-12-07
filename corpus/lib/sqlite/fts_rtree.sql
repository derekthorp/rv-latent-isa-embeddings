CREATE TABLE vocab(i INTEGER PRIMARY KEY, w TEXT);
INSERT INTO vocab(w) VALUES('river'),('stone'),('quiet'),('engine'),('lantern'),('harbor'),('copper'),('meadow'),('signal'),('winter'),('orbit'),('falcon'),('garden'),('thunder'),('ribbon'),('candle'),('silver'),('forest'),('marble'),('pixel'),('canyon'),('ember'),('glacier'),('violet');
CREATE VIRTUAL TABLE notes USING fts5(title, body, tokenize = 'porter unicode61');
WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c WHERE x<200)
  INSERT INTO notes(rowid, title, body) SELECT x,
    (SELECT w FROM vocab WHERE i = 1 + (x*5) % 24) || ' ' || (SELECT w FROM vocab WHERE i = 1 + (x*x) % 24),
    (SELECT group_concat(w || CASE WHEN (x + i) % 4 = 0 THEN 's' WHEN (x + i) % 5 = 0 THEN 'ing' ELSE '' END, ' ')
       FROM vocab WHERE (i * 7 + x * 3) % 5 < 2 OR i = 1 + x % 24)
  FROM c;
CREATE VIRTUAL TABLE box USING rtree(id, minx, maxx, miny, maxy);
WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c WHERE x<350)
  INSERT INTO box SELECT x, (x*37) % 1000, (x*37) % 1000 + 1 + x % 23, (x*x*11) % 1000, (x*x*11) % 1000 + 1 + x % 17 FROM c;
