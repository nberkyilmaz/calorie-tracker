# Calorie tracker

A food, weight and training log that you talk to.

Looking calories up and typing them into an app is the part that makes people stop
tracking. Saying "three dates and 150 g of Greek yoghurt" out loud is not. This project
keeps the talking and gives it somewhere permanent to write: a connector that a voice chat
calls to log food, look up your own labels, and read back what is left for the day.

## What is here so far

- **An importer** for the Markdown log a chat exports (`python cli.py import`). It reads the
  days, entries, label table, estimates, weigh-ins, workouts and notes into SQLite, and checks
  the log on the way in:
  - every day's items add up to its total, and the summary table agrees with the detail
  - every weekday matches its date
  - entries that came in under their own label or estimate (a log that rounds estimates up
    should never be under the label)
- **One schema** (`src/calories/schema.sql`) for the local SQLite file and the Cloudflare D1
  database the connector uses.

Each entry keeps two numbers: what was logged (estimates rounded up, which is what the daily
total uses) and the likely figure when the log gives one. The gap between them is how much the
round-up rule adds.

## Running it

Python 3.11 or newer, no packages to install.

```sh
python cli.py import data/calorie-log.md --snapshot   # read a log, keep a dated copy
python cli.py seed-sql --schema                      # the same import as SQL, for D1
python -m unittest discover -s tests -t .            # the tests
```

## Privacy

The log is health data. `data/` is ignored by git, the tests run on a made-up log
(`tests/fixtures/sample-log.md`), and nothing real is ever committed, private repo or not.
