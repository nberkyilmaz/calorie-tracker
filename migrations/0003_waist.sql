-- The waist, measured every few weeks.
CREATE TABLE IF NOT EXISTS waist (
  id INTEGER PRIMARY KEY,
  date TEXT NOT NULL,
  cm REAL NOT NULL,
  note TEXT,
  source TEXT NOT NULL DEFAULT 'voice',
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
  deleted_at TEXT
);
