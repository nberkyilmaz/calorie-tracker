# Talking to it

The model hears you and decides which tool to call; the server does the numbers and
answers in a sentence or two. When the connector starts, it sends the model your own
rules (from the imported log) and these habits: log every food mentioned, leave the
calories out for anything in your food list, round estimates up, give protein, fat, carbs
and fibre when it can, and never eat exercise back.

## The tools

| Tool | Say something like | Notes |
| --- | --- | --- |
| `log_food` | "Two eggs and 250 ml of almond milk" | One item per food. Grams, a count or ml for a food in your list is enough: the label is used. A number under the label is raised to it. |
| `log_meal` | "Log my usual breakfast" | A meal saved with `save_meal`; a word of its name is enough. |
| `save_meal` | "Save that as my usual breakfast" | Items as for `log_food`. |
| `day_summary` | "Where am I today?" / "What did I eat yesterday?" | Ask for detail to hear each item's number, for fixing. |
| `find_food` | "How much is 150 grams of the Greek yoghurt?" | Looks in your own list first. |
| `save_food` | "The label says 90 per 125 grams, 13 protein" | Or a rule of thumb, with basis "estimate". |
| `log_weight` | "168.6 this morning" | Morning weigh-ins feed the trend; others are kept but not used. A second morning weigh-in on the same day replaces the first; one not said to be the morning's is kept beside it. |
| `log_sleep` | "Slept from 1 to 8:30, felt like a 4" | Goes on the day you woke up. One night a day: saying more about it changes the same night. Hours alone are fine, and hours with the times when you were awake for part of it. |
| `log_workout` | "Leg day: leg press 4 by 10 at five plates" | Never eaten back. |
| `log_lifts` | "Bench, three sets of eight at 135" | Total weight, in the unit the log is in unless the other is said. Each exercise goes under push, pull or legs by its name, which can be said in Turkish ("Göğüs presi, 40 kiloyla 3 set 8 tekrar"). No weight needed for chin-ups, pull-ups, dips and push-ups; on an assisted machine, say how much it helps. Answers with the estimated one-rep max, a new best, the gap to the goal. |
| `lift_progress` | "How's my bench going?" | Best set, change since the first session, distance to the goal. With a day ("What do I do on pull day?"): its exercises, biggest first, and your training note. "What should I train today?" picks the day trained longest ago. |
| `log_event` | "I started creatine today" | Shown on the weight chart. A note about training ("Note for the gym: my lats are weak. Plan: chin-ups first") goes with the lifts, and the exercises after "plan" are listed as planned. |
| `fix_entry` | "That was four dates, not three" / "This morning was 168.2, not 168.6" / "That last set was 110" | Anything logged: a food, a weigh-in, a night, a gym set, a workout, a note. `last` is the latest food, `last weigh-in` and so on the others, or the number from the day's detail. A date moves it to another day. |
| `remove_entry` | "Take the cookie off" / "Delete that note" | The same. Soft delete. A gym workout takes its sets with it. |
| `what_fits` | "What can I still have?" | Your own foods, protein first when you're short, skipping anything past a weekly limit. |
| `weekly_review` | "How was my week?" | Includes the two-week rule: no drop in the weekly average means trim 100 to 200. |
| `progress` | "How's my weight going?" | Trend, rate, goal date, and real maintenance after two weeks of logs. |
| `friend_message` | "The message for my friend" | Your exact format. Ask for the Spanish list and the model translates. |
| `set_targets` | "I'm in Calgary this week" / "Make the target 1,700" / "Four gym days a week" / "Show my weight in kilos" / "Take my target away" | Time zones by city. Without a daily target, the day's total is said and shown alone; after about two weeks `progress` says what you burn, to choose one from. |
| `about_me` | (the model calls it at the start) | Rules, profile, targets, saved meals. |

## Weighing with bones

Weigh the plate (tared) before eating, then the bones afterwards, and say both: "chicken
thighs, 290 grams on the plate, 51 of bones". The server logs the 239 g in between.

## Eating out

Say where: "chicken kofta, two skewers, at Kabob House". Once a dish is saved with its place
("save that as the Kabob House kofta skewer, about 280 each"), the next visit uses that
restaurant's version first, so it is counted the same way every time.

## When a food isn't in the list

The model estimates it, rounding up, and says so. If there's a label, read it out and it is
saved for next time: the second time is one sentence.
