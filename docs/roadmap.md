# Roadmap

Done:

- Import and check the exported log; one schema for SQLite and D1.
- The connector: 17 tools, label maths, rounding up, bones, weekly limits, saved meals,
  fixes, the weekly review, progress, the end-of-day message.
- The Worker on D1, behind a token; the dashboard.

Next:

- **Real maintenance on the dashboard** once there are 14 logged days: the estimate from the
  logged numbers and from the likely ones, side by side, and what the round-up rule costs.
- **An evening nudge.** A Worker cron at 9 pm that pushes the day's total and the protein gap
  to the phone (ntfy), and the end-of-day message ready to forward.
- **Evals for the food parser.** The imported days are weighed, hand-checked entries: a test
  set for how far a model's estimate for "half a 572 g shawarma wrap with sauce" lands from
  the owner's number. Grows every day something is logged.
- **Restaurant memory.** Dishes saved with their place, so "the usual at Kabob House" is one
  sentence and is counted the same way every time.
- **Gym progress.** Lifts parsed from the workout details, with the bench press goal.
- **OAuth** instead of a token in the URL, if the connector is ever shared.
- **Fewer round trips.** Batch the reads each tool makes into one D1 call.
