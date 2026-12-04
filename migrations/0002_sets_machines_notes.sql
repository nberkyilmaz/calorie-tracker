-- Sets with weights of their own, what a machine weighs, and more kinds of notes.
ALTER TABLE lifts ADD COLUMN set_list TEXT;
ALTER TABLE events ADD COLUMN kind TEXT;
ALTER TABLE notes ADD COLUMN deleted_at TEXT;
CREATE TABLE IF NOT EXISTS exercises (
  name TEXT PRIMARY KEY,
  machine TEXT,
  start_lb REAL,
  note TEXT,
  next_lb REAL,
  next_sets INTEGER,
  next_reps INTEGER,
  next_note TEXT,
  updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
