-- What the owner called a gym session, when it started and ended, and how long it took.
ALTER TABLE workouts ADD COLUMN said TEXT;
ALTER TABLE workouts ADD COLUMN started TEXT;
ALTER TABLE workouts ADD COLUMN ended TEXT;
ALTER TABLE workouts ADD COLUMN minutes INTEGER;
ALTER TABLE workouts ADD COLUMN timing TEXT;
