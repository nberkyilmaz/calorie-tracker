# Calorie tracker

A food, weight and training log you talk to.

**[Try it with a made-up person's log](https://nberkyilmaz.com/calorie-tracker/)**: ten weeks of Sam, who doesn't exist.

Looking calories up and typing them into an app is the part that makes people stop
tracking. Saying "three dates and 150 grams of the Greek yoghurt" out loud is not. So
this keeps the talking, in a voice chat on the phone, and gives the chat somewhere
permanent to write: an [MCP](https://modelcontextprotocol.io) connector that logs food,
works calories out from your own labels, and answers with the running total and what is
left for the day.

```
"Log three dates and 150 grams of the Liberté yoghurt."

  Logged Sukkary dates, 3: 120 (label); Liberté 0% Greek yoghurt, 150 g: 95 (label),
  14 g protein. Today: 1,215 of 2,000, 785 left. Protein 74 g of 110 to 140.
```

## How it works

```mermaid
flowchart LR
  phone["Voice chat on the phone"] -- "MCP over HTTPS<br/>(26 tools)" --> worker
  dash["Dashboard (phone or laptop)"] -- "/api, Bearer token" --> worker
  subgraph cf["Cloudflare, free plan"]
    worker["Python Worker<br/>src/worker.py"] --> d1[("D1 (SQLite)")]
  end
  laptop["Laptop: python cli.py"] -- "import an exported log<br/>→ seed SQL" --> d1
```

- **The connector** (`src/calories/mcp.py`, `tools.py`) speaks MCP over Streamable HTTP
  without a session: every request is one JSON-RPC message and one JSON answer, so a
  stateless Worker serves it. It is written from the spec with the standard library.
- **The service** (`service.py`, `analytics.py`) does the arithmetic the model shouldn't:
  label maths (grams, counts, millilitres, pieces), rounding estimates up, raising a spoken
  number that comes in under its label, bones weighed on the plate, weekly limits ("two
  cans of albacore a week"), day totals with a likely range, the weight trend, the weekly
  review and real maintenance from your own intake and weight.
- **One codebase, two stores.** The same Python runs on the laptop on SQLite and in the
  Worker on D1, behind a three-method `Store` interface.
- **The dashboard** (`web/`) is one page with no libraries: today against the target with the week's average
  beside it, protein with what is left, the weigh-ins and their 7-day average with notes that explain a jump
  (starting creatine, the first gym day, a salty meal) and the goals with the day each comes at this rate, four
  weeks of calories with the likely range on each bar, the weekly review with a verdict, where the calories went, and the food list. A Gym tab has the training week (what
  each day was, what is next), the split and the standing plan, the sessions, and a card for every lift: last time,
  the best, the next time, and its estimated max over the sessions. A Notes tab lists every note there is.
- **Anything said can be corrected by voice** (`corrections.py`): a food, a weigh-in, a night, a gym
  set, a workout or a note, by "last" or by its number in the day's detail.
- **A day can end at 5 am** (`clock.py`), so a set at 1 am counts for the evening it belongs to, and a day
  has one gym session, whose name and details follow its sets (`sessions.py`). Something under the wrong
  day moves in one go (`moving.py`).
- **The gym log knows the machines** (`machines.py`): what one weighs empty is kept, so "45 and 10 a side" is the same
  total every time. An entry holds sets that differ, and a warm-up never counts towards a best. The next day comes from
  the owner's own split (`rotation.py`), which a skipped or swapped day moves along.
- **A verdict on the week** (`analytics.verdict`): this week's average weight against last week's, and what that
  means for the target. It is careful on purpose: one slow week changes nothing, half a week never does, and it won't
  suggest eating very little. What the owner burns a day is worked out from their own log and said as a range until there
  are four weeks of it.
- **A long plan** (`phases.py`): a cut to a weight, then maintenance with a target of its own, and the date it is all
  for. A day is always judged by the target it had. The waist (`waist.py`) goes beside it, every few weeks.
- **More than one person.** Each has a token and a database of their own, so the token alone says
  whose log it is. A log can be in lb or kg, in English or Turkish, and leave out the gym, sleep or
  the end-of-day message; the model is then offered only the tools that person uses.
- **A demo** (`scripts/demo.py`) writes ten weeks of a made-up person's log through the same tools and saves what the
  dashboard would get. The page shows it at `/?demo`, or as a folder of files that needs no server. A test fails when
  the app has moved on and the demo hasn't.
- **The importer** (`parse.py`, `importer.py`, `checks.py`) reads the Markdown log a chat
  exports, checks it (every day adds up, the summary agrees with the detail, weekdays match
  dates, no entry under its own label) and turns it into rows. **The exporter** (`export.py`)
  writes the log back out in the same shape, and the importer reads it back to the same totals.

## What you can say

| You say | What happens |
| --- | --- |
| "Two eggs and a slice of toast" | `log_food`, estimated and rounded up, with the running total |
| "52 grams of sukkary dates" | the label in your food list does the maths: 170 |
| "290 grams of chicken thighs, the bones were 51" | logs the 239 g of meat |
| "The label says 230 calories per 40 grams, 5 of protein" | `save_food`: next time it's one sentence |
| "Log my usual breakfast" | every item of a saved meal at once |
| "Actually that was four dates, not three" | `fix_entry` on the last item, from the label again |
| "What can I still eat? I'm short on protein" | portions of your own foods that fit, most protein per calorie first |
| "168.6 this morning" | `log_weight`, with the 7-day average against last week |
| "I weighed again after the bathroom, 168.2" | replaces the first, so one morning weigh-in counts |
| "Slept from 1 to 8:30, felt like a 4" | `log_sleep`, on the day you woke up, with the week's average |
| "How was my week?" | averages, days over or well under, protein and fibre, the weight trend, and whether to change anything |
| "My waist is 90 centimetres" | `log_waist`: how it moved, against your height, with the BMI |
| "I'm cutting to 150, then holding on 2,100" | `set_phase`: both phases, when each comes, and whether you are on time |
| "I'm starting maintenance" | `set_phase`: the daily target switches; the days before keep theirs |
| "The message for my friend" | the end-of-day totals in your exact format |
| "Bench, three sets of eight at 135" | `log_lifts`: estimated max, any new best, distance to your 225 goal |
| "Move that gym session to yesterday" | `move_entries`: the session, its sets and its notes; or everything logged after a time |
| "Leg curl, 30, 40 and 50 for ten, the first was a warm-up" | `log_lifts`: one entry with three sets, of which two count |
| "Leg press, 45 and 25 a side" | `log_lifts`: the total from the plates and what that machine weighs empty |
| "My split is push, pull, legs, then upper body" | `training_plan`: kept, and the next day follows it |
| "What should I train today?" | `lift_progress`: the next day of your split, your best sets and the weight planned for next time |
| "What's on my list for this app?" | `list_notes`: every note, or one kind of them |
| "What do I do on pull day?" | `lift_progress`: the day's exercises, biggest first, with your best sets and your own plan |
| "The usual at Kabob House" | the dish saved with that place, counted the same way every time |

The full list, and what is left to the model versus the server, is in [docs/voice.md](docs/voice.md).

## Running it

Python 3.11 or newer. No packages.

```sh
python -m unittest discover -s tests -t .            # 361 tests
python cli.py import data/calorie-log.md --snapshot   # read an exported log into data/calories.db
python cli.py backup                                 # a checked copy of the live database, in data/backups/
python cli.py serve                                  # the connector and the dashboard on localhost
python cli.py stdio                                  # the connector for a local MCP client
python cli.py export                                 # the whole log as Markdown
python scripts/demo.py --site demo-site              # the dashboard with a made-up log, as files for any web server
```

Deploying your own (a D1 database, a secret, `wrangler deploy`, adding the connector) is
[docs/deploy.md](docs/deploy.md). How it is put together, and why, is in
[docs/architecture.md](docs/architecture.md) and [docs/decisions.md](docs/decisions.md).

## Privacy

The log is health data. `data/` is ignored by git, the tests run on a made-up log
(`tests/fixtures/sample-log.md`), and nothing real is ever committed. The connector and the
API need a 256-bit token; without one configured, the Worker answers nothing but `/health`.

## Licence

[MIT](LICENSE).
