# Roadmap

Done:

- Import and check the exported log; one schema for SQLite and D1.
- The connector: 17 tools, label maths, rounding up, bones, weekly limits, saved meals,
  fixes, the weekly review, progress, the end-of-day message.
- The Worker on D1, behind a token; the dashboard.
- Reads batched into single D1 round trips (about 0.2 s a tool once warm).
- The evening nudge, built and off by default.

Next:

- **Real maintenance on the dashboard** once there are 14 logged days: the estimate from the
  logged numbers and from the likely ones, side by side, and what the round-up rule costs.
- **Turn the evening nudge on** (built, off until a ntfy topic is set; the push itself has not
  been tried end to end yet).
- **Evals for the food parser.** The imported days are weighed, hand-checked entries: a test
  set for how far a model's estimate for "half a 572 g shawarma wrap with sauce" lands from
  the owner's number. Grows every day something is logged.
- **Restaurant memory.** Dishes saved with their place, so "the usual at Kabob House" is one
  sentence and is counted the same way every time.
- **Gym progress.** Lifts parsed from the workout details, with the bench press goal.
- **OAuth** instead of a token in the URL, if the connector is ever shared.
