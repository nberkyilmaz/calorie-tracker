# Architecture

## The pieces

| Module | What it does |
| --- | --- |
| `src/worker.py` | The Cloudflare Worker's entry: hands each request to `web.route` with a D1 store |
| `calories/web.py` | Routes: `/mcp/<token>` (or `/mcp` with a Bearer token), `/api/overview`, `/api/tool`, `/api/export`, `/api/nudge`, `/health` |
| `calories/mcp.py` | JSON-RPC 2.0 and the MCP methods: `initialize`, `tools/list`, `tools/call`, `ping`, notifications |
| `calories/tools.py` | The 26 tool definitions, written for a model hearing speech, which of them a person is offered, and their argument checks |
| `calories/service.py` | `Tracker`: every operation, each returning a `Reply` (speakable text plus data) |
| `calories/corrections.py` | Changing or removing anything logged, by "last" or by number |
| `calories/sessions.py` | The day's one gym session: its name and details written from its sets, its start, end and length, and which sets are logged already |
| `calories/moving.py` | A session, or everything from a time on or up to one, to another day |
| `calories/sleep.py` | Nights: clock times, hours, what was said later about the same night |
| `calories/analytics.py` | Pure functions: day totals, weight trend, the weekly review and its verdict, maintenance, sources, what fits |
| `calories/foods.py` | Reading labels and rules of thumb; matching what was said to a food |
| `calories/clock.py` | The owner's local date and time, and the hour their day ends, with North American daylight time worked out by rule |
| `calories/store.py` | The `Store` interface (`all`, `run`, `batch`) and SQL rendering for seed files |
| `calories/sqlite_store.py`, `d1.py` | The two stores |
| `calories/parse.py`, `importer.py`, `checks.py` | Reading and checking an exported Markdown log |
| `calories/export.py` | The whole log back out as Markdown, in the shape the importer reads |
| `calories/lifts.py` | Which gym day an exercise belongs to and how big a lift it is; the lifts by push, pull, legs and shoulders |
| `calories/machines.py` | What an exercise is done on: totals from plates per side, one name per lift, the weight planned for next time |
| `calories/rotation.py`, `plan.py` | The owner's split and which day of it is next; the standing plan |
| `calories/phases.py` | The cut, then maintenance, each with a target; the milestone and whether the plan is on time |
| `calories/waist.py` | The waist every few weeks, with the BMI and the waist against the height |
| `calories/notes.py` | Kinds of notes, where each shows, and the list of all of them |
| `calories/backup.py` | A checked copy of the live database, a page at a time, and the SQL that puts one back |
| `calories/local.py` | The local HTTP server (with the dashboard) and the stdio transport |
| `web/` | The dashboard: `index.html`, `app.js` with `gym.js`, `weight.js` and `notes.js`, `style.css`, and `tr.js` with every sentence in Turkish, served as Workers static assets |

## A voice request, end to end

1. The phone's voice chat decides to call `log_food` with
   `{"items": [{"food": "Sukkary dates, 3"}]}` and POSTs the JSON-RPC message to
   `/mcp/<token>`.
2. Workers static assets don't have that path, so the Worker runs. `web.route` checks the
   token with a constant-time comparison and passes the body to `mcp.handle_post`.
3. `tools.call` validates the arguments; `Tracker.log_food` reads the settings and the food
   list, matches "Sukkary dates" to "Fresh sukkary dates" (one name contains the other, and
   the head word "date" is said), works out 3 × 40 kcal from the owner's own figure, rounds
   up to a multiple of five and inserts the entry.
4. It reads the day back (entries plus any rounding an imported day carried), checks the
   weekly limits the item touches, and answers in one or two sentences. The model reads
   that to the owner.

About 300 to 800 ms from a laptop in Toronto, most of it D1 round trips.

## More than one person

Each person is a D1 database and a token: the binding `DB` with the secret `MCP_TOKEN`, then `DB_2`
with `MCP_TOKEN_2`, up to four. `web.whose` compares the request's token with each of them (in
constant time) and hands `web.route` that person's store, so nothing above the store knows there is
anyone else, and no query can reach another person's rows.

What differs between people is in their own `settings` table: `unit` (lb or kg; weights are stored in
lb either way), `language` and `extras`, the parts they keep besides food and weight (gym, sleep, the
end-of-day message). `tools.offered` leaves out the tools and the fields of parts they don't keep.
The connector's instructions tell the model which language to answer in; the tools themselves reply
in English and the model translates. Exercises are kept under their English names whatever they were
called (`lifts.exercise_name`), so one lift has one history, and `web/tr.js` has each one in Turkish. The dashboard translates itself from `web/tr.js`, and a test
fails if it can show a sentence that has no line there.

## The data model

`schema.sql` is the one schema for both stores. Every row carries a `source`: `import` for
rows read from an exported log, `voice` for rows from the connector. An import deletes and
rewrites only `import` rows, so it can be run again without touching anything logged since.
Foods are upserted by `(source, name)` instead, because voice entries may point at them.

An entry keeps both numbers: `kcal` as logged (estimates rounded up, which is what the day's
total uses) and `kcal_likely_low/high` when there is an honest best guess. A day from an
import can also carry `kcal_adjust` (the log rounded the whole day up) and day-level macros,
because the exported log only had macros per day.

Deletes are soft (`deleted_at`), so "remove that" can be undone by hand.

`schema.sql` is what a new database gets. One that exists already gets the same from the files in
`migrations/`, which only add columns and tables: the version that is running keeps working on a
database that has been migrated, so the databases change first and the code second. A file on the laptop
is brought up to date when it is opened. A test checks that the two ways end in the same schema.

## Things the runtime needed

- **Python Workers** run Pyodide, here Python 3.14. With no packages, plain `wrangler deploy`
  works, given the flags `python_workers` and `disable_python_external_sdk` (the SDK that ships
  in the runtime).
- **Nulls.** A Python `None` reaches D1's `bind()` as JavaScript `undefined`, which D1
  rejects; `d1.py` passes a real JavaScript `null`. Going the other way, SQL `NULL` arrives as
  Pyodide's `JsNull`, which is turned back into `None`.
- **No time zone database** is assumed in the Worker, so `clock.py` works daylight time out
  from the North American rule (second Sunday in March to first Sunday in November).
- **The free plan** allows 50 D1 queries per request and little CPU, so each tool runs a
  handful of queries and the dashboard's one overview request does the rest. Seeding a
  database goes through `wrangler d1 execute --file`, which has no such limit.

## The importer

The chat exported its log as Markdown with a fixed shape: rules, profile, a summary table,
a section per day (`### Wed Nov 18 - logged 2,000 kcal (...)`), a label table and a list of
estimates. The parser relies on those headings and keeps anything it can't place as a note
with a warning. The year comes from the "Last updated" line; a date more than a week after
it belongs to the year before.

Food matching (`foods.match_food`) needs one name to contain the other, ignoring
preparation words ("baked", "skinless") and containers ("tray", "pack"), and needs the
food's head word to appear in what was said: so "Milk chocolate" never becomes "Milk
chocolate covered almonds", while "Albacore tuna" does find "Ocean's albacore flaked white
tuna". Accents are ignored, since speech-to-text writes "Liberte" as often as "Liberté".
