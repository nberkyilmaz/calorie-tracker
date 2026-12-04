# Decisions

**D1. The voice chat stays the way food comes in.** Typing into an app is what made
tracking stop before; talking didn't. The project gives the chat somewhere permanent to
write instead of replacing it. The dashboard is for looking back, with a text box for when
talking isn't possible.

**D2. An MCP connector, not an app.** The chat already understands "half a 572 g wrap with
sauce"; what it lacked was memory, the owner's labels, and arithmetic it can be trusted
with. A connector adds exactly those, and works from any MCP client.

**D3. The server does the arithmetic, the model does the language.** The model turns speech
into items and estimates what has no label. The server does label maths, rounding,
running totals, weekly limits and trends, so the numbers don't drift with the model.

**D4. A number under its label gives way to the label.** The log's rule is "be
conservative: round up". If the model says 150 for 50 g of cheddar and the label says 200,
200 is logged and the answer says so.

**D5. Two numbers per entry.** What was logged (rounded up) and the likely figure. The total
uses the first, the maintenance estimate the second, and the gap shows what the round-up
rule costs.

**D6. One Python codebase for the laptop and the Worker.** A `Store` with three methods
hides SQLite versus D1. The project has no Python packages at all, which also keeps the
Worker on plain `wrangler deploy`.

**D7. Cloudflare Workers and D1, free plan.** Always on, no cold-start sleep to wait through
in a voice conversation, no server to keep patched, and the account already runs another
project's Worker. A VPS was ruled out because the one available runs other jobs that must
not be disturbed.

**D8. MCP written from the spec, stateless.** Streamable HTTP allows a server to answer each
POST with plain JSON and keep no session. That fits a Worker, needs no SDK, and is small
enough (`mcp.py`) to read in one sitting.

**D9. A token in the path, for now.** Voice clients add a connector by URL. A 256-bit token
in the path (or a Bearer header) is the simplest thing that keeps the log private; it is
compared in constant time and can be replaced with one `wrangler secret put`. OAuth is the
upgrade if the connector is ever shared.

**D10. Health data never goes in git.** Not in a private repo either: a repo can be made
public later and its history goes with it. Tests run on a made-up log.

**D11. Notes explain the weight chart.** Starting creatine, the first gym day and salty
meals move the scale for days. They are kept as events and drawn on the chart so a jump
reads as water, not failure. Progress is judged by the weekly average.

**D12. Answers are written to be heard.** One or two sentences, numbers rounded, the
running total last. Long notes are cut to their first clause.

**D13. One morning weigh-in a day, and the last word counts.** The first one used to count, and a
second was simply added beside it, so a correction changed nothing. Now a weigh-in said to be the
morning's replaces the earlier one. One that isn't said to be is kept beside it, so an evening
weigh-in can't quietly take the morning's place.

**D14. One pair of tools corrects everything.** `fix_entry` and `remove_entry` take a food, a
weigh-in, a night, a gym set, a workout or a note. A pair of tools for each would mean ten more to
choose from, and each new tool asks for permission once on the phone.

**D15. A database for each person, not a column.** Two people share the code and the Worker, never a
table. A missing `WHERE` can't show one person's log to the other, a backup is one person's file, and
taking someone out is deleting a database.

**D16. A night belongs to the day you wake up.** Someone who falls asleep at 11 pm one night and at
5 am the next still has one night per day, next to the food and the weigh-in it affects.

**D17. An exercise has one name in the log, whatever language it was said in.** "Barfiks" and
"pull-up" are the same lift, with one best set and one history, and the name decides push, pull or legs.
The model is asked for the English gym name; the server also knows the common Turkish ones, for when
it passes on what it heard. The page turns the name back into Turkish.

**D18. No target is a target too.** A new log used to count against a made-up 2,000 until the owner chose
a number. Someone who doesn't know theirs would eat to it. Now only totals are said and shown until there
is a target, and the log works out what they burn, which is where a good one comes from.

**D19. The day ends when the owner says it does.** A gym session that runs past midnight belongs to the
evening it started. The hour is a setting, midnight unless it is changed, and a night logged earlier than
that ends the day too. The date on the calendar, said at 1 am, means the same evening: models fill in
the date even when they are told to leave it out. Only moving something takes the date literally.

**D20. One gym session a day, written from its sets.** Sets made a session by themselves, and telling the
chat about the workout made a second one. Now both go into the same one, in either order. Its name is what
the owner called it plus what the sets show they also trained, and it is written again after every change.
The same line of several sets isn't saved twice, but one more set like the last is, because that is how people log
between sets. A list of single sets that are all there already is saved, with a word about it: it can be the
next round of a superset, and a set too many is easier to take out than one that was never saved.

What was told is never overwritten by what is told later. A second name adds its days to the first, or leaves it as a
line in the details. And a model can send the sets and the story in the same moment, so the row is only
written over what was read: when another call was quicker, it is read again and the change made again.

**D21. Times that were said win over times that were logged.** A session logged set by set has a start, an
end and a length without anyone saying them. One told afterwards doesn't, so those are marked as coming
from the log, and whatever the owner says replaces them.

**D22. Databases change first, and only by adding.** Every migration adds columns or tables. The old code
runs on the new database, so a bad deploy is undone with `wrangler rollback` and the data stays where it is.

**D23. Sets that differ stay one entry.** An entry keeps its columns (sets, reps, weight), which are its
working sets and the best of them, and gets a list of every set only when they aren't all the same. So old
entries needed no change, and code that doesn't know the list still reads a sensible number.

**D24. The server adds the plates.** The model used to add the bar itself, and the same machine came out
differently from week to week. Now it passes on what is on one side and the server adds what is saved for that
machine. When nothing is saved it counts only the plates and says so.

**D25. The split is the owner's own words.** "Legs + shoulders" is read for the muscles it names, and a
session is matched to the day it fits best, of equals the one that was due first. Nobody has to say which day they did,
and a day done out of order moves the rest along. They can say what is next, which counts until they train.

**D26. The plan is not a note.** Rules such as "no deadlifts" used to be repeated in every new training note.
They are one text now, without a date, changed where it stands.

**D27. Notes have four kinds.** Two show somewhere (on the weight chart, with the lifts) and two only in the
list. A note from before kinds were kept says by its first words which it is.

**D28. The verdict would rather wait.** The old rule looked for no drop in two weeks. The new one says every
week what the average means: 1 to 2 lb lost is right, over 2 is too fast, and under 0.5 is slow. One slow week is
water as often as not, so only the second in a row suggests eating less, and never less than 1,500 kcal.
A week needs four morning weigh-ins to be compared.

**D29. Weeks are compared by the days that were weighed.** On a Thursday, this week's average stands for Monday to
Thursday and last week's for all of it: five and a half days apart, not seven. The averages alone made a good week
look slow until Sunday, so the loss is scaled to a week, and nothing is suggested before the week is over.

**D30. What is burned a day is a range until it settles.** The estimate is intake plus what the scale says it was
short by. In the first week of a cut the scale drops by water, which would count as 1,000 kcal a day that nobody
burned, so that week is left out. The range comes from how much the mornings scatter around the line, and it
becomes one number after four weeks of data.

**D31. A phase is a target with a beginning.** Starting maintenance switches the daily target, and the days
before it are still judged by the cut's, in the chart and in the review. Nothing switches by itself: the app says the
goal is reached and the owner starts the next phase.

**D32. The waist is asked for rarely.** It moves slowly and a tape is imprecise, so a second measurement within two
weeks is kept with a word about waiting, and nothing reminds anyone daily. BMI and waist to height are shown
together because either alone misleads someone who lifts.

**D33. Reading never writes.** A test calls everything that only reads, twice, and compares the whole database
before and after. It is there because asking about an exercise once cleared what was saved for it.
