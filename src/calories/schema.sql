-- One schema for both stores: the local SQLite file and the Cloudflare D1 database.
-- A database made before a change gets it from migrations/.
-- Rows carry a `source`: 'import' for rows read from an exported log (replaced on every
-- import), 'voice' for rows logged through the connector, 'web' for the dashboard.

CREATE TABLE IF NOT EXISTS meta (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

-- Targets and preferences. Rows with source 'owner' were set on purpose and an import
-- never overwrites them.
CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL,
  source TEXT NOT NULL DEFAULT 'owner',
  updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

-- The logging rules, in the owner's words.
CREATE TABLE IF NOT EXISTS rules (
  id INTEGER PRIMARY KEY,
  text TEXT NOT NULL,
  source TEXT NOT NULL DEFAULT 'import'
);

CREATE TABLE IF NOT EXISTS profile (
  id INTEGER PRIMARY KEY,
  key TEXT,
  value TEXT NOT NULL,
  source TEXT NOT NULL DEFAULT 'import'
);

-- Calories and nutrients for `amount` of `unit`, the way a label gives them.
CREATE TABLE IF NOT EXISTS foods (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  basis TEXT NOT NULL CHECK (basis IN ('label', 'estimate')),
  kcal_low REAL,
  kcal_high REAL,
  amount REAL,
  unit TEXT CHECK (unit IN ('g', 'ml', 'piece')),
  amount_grams REAL,
  pieces REAL,
  piece_kcal_low REAL,
  piece_kcal_high REAL,
  protein_g REAL,
  fat_g REAL,
  carbs_g REAL,
  fibre_g REAL,
  salty INTEGER NOT NULL DEFAULT 0,
  place TEXT,
  notes TEXT,
  source_text TEXT,
  source TEXT NOT NULL DEFAULT 'voice',
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
  UNIQUE (source, name)
);

-- What an exported log says about a whole day. Days logged by voice need no row here:
-- their totals come from their entries.
CREATE TABLE IF NOT EXISTS days (
  date TEXT PRIMARY KEY,
  weekday TEXT,
  kcal_stated INTEGER,
  kcal_adjust INTEGER NOT NULL DEFAULT 0, -- stated total minus the items: a day rounded up
  kcal_likely_low INTEGER,
  kcal_likely_high INTEGER,
  protein_g REAL,
  fat_g REAL,
  carbs_g REAL,
  fibre_g REAL,
  note TEXT,
  source TEXT NOT NULL DEFAULT 'import'
);

CREATE TABLE IF NOT EXISTS entries (
  id INTEGER PRIMARY KEY,
  date TEXT NOT NULL,
  time TEXT,
  position INTEGER NOT NULL DEFAULT 0,
  name TEXT NOT NULL,
  text TEXT NOT NULL,
  kcal INTEGER NOT NULL, -- as logged: an estimate is rounded up
  kcal_likely_low INTEGER,
  kcal_likely_high INTEGER,
  protein_g REAL,
  fat_g REAL,
  carbs_g REAL,
  fibre_g REAL,
  grams REAL,
  ml_low REAL,
  ml_high REAL,
  count REAL,
  food_id INTEGER REFERENCES foods (id),
  place TEXT,
  note TEXT,
  source TEXT NOT NULL DEFAULT 'voice',
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
  deleted_at TEXT
);
CREATE INDEX IF NOT EXISTS entries_by_date ON entries (date);

CREATE TABLE IF NOT EXISTS weigh_ins (
  id INTEGER PRIMARY KEY,
  date TEXT NOT NULL,
  time TEXT,
  lb REAL NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('morning', 'daytime', 'other')),
  note TEXT,
  source TEXT NOT NULL DEFAULT 'voice',
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
  deleted_at TEXT
);
CREATE INDEX IF NOT EXISTS weigh_ins_by_date ON weigh_ins (date);

CREATE TABLE IF NOT EXISTS workouts (
  id INTEGER PRIMARY KEY,
  date TEXT NOT NULL,
  summary TEXT NOT NULL,
  kcal_estimate INTEGER,
  details TEXT,
  said TEXT, -- what the owner called a gym session (the summary adds what its sets show)
  started TEXT, -- HH:MM
  ended TEXT,
  minutes INTEGER,
  timing TEXT, -- 'said' by the owner, or 'logged': from when the sets were logged
  source TEXT NOT NULL DEFAULT 'voice',
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
  deleted_at TEXT
);

-- Things that move the scale or the appetite: starting creatine, a salty dinner, a cold.
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY,
  date TEXT NOT NULL,
  text TEXT NOT NULL,
  section TEXT,
  kind TEXT, -- 'body' (on the weight chart), 'training', 'general' or 'app'. NULL in older rows: see notes.kind_of
  source TEXT NOT NULL DEFAULT 'voice',
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
  deleted_at TEXT
);

-- Notes from an exported log that have no date.
CREATE TABLE IF NOT EXISTS notes (
  id INTEGER PRIMARY KEY,
  section TEXT,
  text TEXT NOT NULL,
  source TEXT NOT NULL DEFAULT 'import',
  deleted_at TEXT
);

-- What the last import's checks found.
CREATE TABLE IF NOT EXISTS checks (
  id INTEGER PRIMARY KEY,
  check_name TEXT NOT NULL,
  level TEXT NOT NULL CHECK (level IN ('ok', 'look', 'error')),
  message TEXT NOT NULL,
  item TEXT
);

-- Meals eaten often ("my usual breakfast"), logged in one go. `items` is the JSON list
-- log_food takes.
CREATE TABLE IF NOT EXISTS meals (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE COLLATE NOCASE,
  items TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

-- Sets from the gym, for progress toward the owner's lift goals. When the sets of a row differ, `set_list`
-- has each one as JSON, and sets, reps and weight_lb are its working sets and the best of them.
CREATE TABLE IF NOT EXISTS lifts (
  id INTEGER PRIMARY KEY,
  date TEXT NOT NULL,
  exercise TEXT NOT NULL,
  sets INTEGER NOT NULL DEFAULT 1,
  reps INTEGER NOT NULL,
  weight_lb REAL NOT NULL,
  set_list TEXT,
  note TEXT,
  source TEXT NOT NULL DEFAULT 'voice',
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
  deleted_at TEXT
);
CREATE INDEX IF NOT EXISTS lifts_by_exercise ON lifts (exercise, date);

-- What an exercise is done on, and what the owner means to lift next time.
CREATE TABLE IF NOT EXISTS exercises (
  name TEXT PRIMARY KEY,
  machine TEXT,
  start_lb REAL, -- what it weighs with no plates on it, 0 when that isn't counted
  note TEXT,
  next_lb REAL,
  next_sets INTEGER,
  next_reps INTEGER,
  next_note TEXT,
  updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

-- The waist at the navel, every few weeks.
CREATE TABLE IF NOT EXISTS waist (
  id INTEGER PRIMARY KEY,
  date TEXT NOT NULL,
  cm REAL NOT NULL,
  note TEXT,
  source TEXT NOT NULL DEFAULT 'voice',
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
  deleted_at TEXT
);

-- Nights. One belongs to the day the owner woke up, however late they went to bed.
CREATE TABLE IF NOT EXISTS sleep (
  id INTEGER PRIMARY KEY,
  date TEXT NOT NULL,
  asleep TEXT,
  awake TEXT,
  hours REAL NOT NULL, -- can be less than the time between the two
  feel INTEGER CHECK (feel BETWEEN 1 AND 5),
  note TEXT,
  source TEXT NOT NULL DEFAULT 'voice',
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
  deleted_at TEXT
);
CREATE INDEX IF NOT EXISTS sleep_by_date ON sleep (date);
