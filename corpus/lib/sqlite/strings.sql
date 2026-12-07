CREATE TABLE syl(i INTEGER PRIMARY KEY, s TEXT);
INSERT INTO syl(s) VALUES('ka'),('Lo'),('mi'),('NE'),('ru'),('ta'),('so'),('Vi'),('xe'),('qu'),('ba'),('Zo'),('pe'),('di'),('gh'),('wy');
CREATE TABLE w(id INTEGER PRIMARY KEY, word TEXT, tag TEXT COLLATE NOCASE, pad TEXT COLLATE RTRIM);
WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c WHERE x<1500)
  INSERT INTO w SELECT x,
    (SELECT s FROM syl WHERE i = 1 + (x*7) % 16) || (SELECT s FROM syl WHERE i = 1 + (x*x) % 16) ||
      CASE WHEN x % 3 THEN (SELECT s FROM syl WHERE i = 1 + (x*11 + x/16) % 16) ELSE '' END,
    CASE x % 4 WHEN 0 THEN 'Alpha' WHEN 1 THEN 'ALPHA' WHEN 2 THEN 'beta' ELSE 'Gamma' END,
    printf('%-*s', x % 7, 'p' || (x % 5))
  FROM c;
CREATE INDEX w_tag ON w(tag);
CREATE INDEX w_word ON w(word COLLATE NOCASE);
