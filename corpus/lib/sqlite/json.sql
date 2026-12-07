CREATE TABLE doc(id INTEGER PRIMARY KEY, body TEXT, bin BLOB);
WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c WHERE x<400)
  INSERT INTO doc(id, body) SELECT x, json_object(
      'id', x, 'name', 'user' || x, 'score', (x*37) % 101 + 0.25,
      'active', json(CASE WHEN x % 3 THEN 'true' ELSE 'false' END),
      'tags', json_array('t' || (x % 5), 't' || (x % 7), x % 11),
      'addr', json_object('zip', printf('%05d', (x*7919) % 100000), 'geo', json_array(x / 10.0, -x / 4.0)),
      'note', CASE WHEN x % 4 = 0 THEN NULL ELSE 'line "' || x || '"\n' END)
  FROM c;
UPDATE doc SET bin = jsonb(body);
CREATE INDEX doc_score ON doc(body ->> '$.score');
