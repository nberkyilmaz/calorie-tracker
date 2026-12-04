# Roadmap

Done:

- Import and check the exported log; one schema for SQLite and D1.
- The connector: 17 tools, label maths, rounding up, bones, weekly limits, saved meals,
  fixes, the weekly review, progress, the end-of-day message.
- The Worker on D1, behind a token; the dashboard.
- Reads batched into single D1 round trips (about 0.2 s a tool once warm).
- The evening nudge, built and off by default.
- Markdown export that the importer reads back to the same totals.
- Restaurant memory, amounts said as words, gym sets toward the lift goals.
- The weekly verdict, maintenance as a range until it settles, phases with targets of their own and a milestone, the
  waist with the BMI, protein with what is left, a card and a chart for every lift.
- Sets that differ in one entry, with warm-ups and drop sets; machines that remember what they weigh; the owner's own split,
  a standing plan, and notes of four kinds with a list of all of them.
- A day that ends at 5 am, one gym session a day with its start, end and length, moving things to another
  day in one go, shoulders as a group of their own, and migrations for databases that exist.
- Corrections by voice for anything logged; sleep logged by voice; a second person with their own
  database, in kg and Turkish.

Next:

- **Sleep on the dashboard** once there are about two weeks of nights: last night under Today, the
  average in the weeks table, hours and bedtime as a chart in the Weight tab. Whether short nights go
  with days over the target needs a month or more.
- **What the round-up rule costs**, once maintenance has settled: the estimate from the logged numbers and from the
  likely ones, side by side.
- **Turn the evening nudge on** (built, off until a ntfy topic is set; the push itself has not
  been tried end to end yet).
- **Evals for the food parser.** The imported days are weighed, hand-checked entries: a test
  set for how far a model's estimate for "half a 572 g shawarma wrap with sauce" lands from
  the owner's number. Grows every day something is logged. Needs an API key and an agreed
  budget before it runs, since every run spends money.
- **Lifts in the export.** Sets are kept in the export as workout lines; importing them back
  into the lifts table would make the round trip complete for the gym too.
- **OAuth** instead of a token in the URL, if the connector is ever shared.
