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
| `log_waist` | "My waist is 90 centimetres" / "35 and a half inches" | At the navel, every two to four weeks. Says how it moved, the waist against your height, and the BMI. |
| `log_sleep` | "Slept from 1 to 8:30, felt like a 4" | Goes on the day you woke up. One night a day: saying more about it changes the same night. Hours alone are fine, and hours with the times when you were awake for part of it. |
| `log_workout` | "Leg day, from 6 to 7:15" | Never eaten back. A gym session joins the sets already logged that day, so there is one a day. Say when it was or how long it took, or leave it to when the sets were logged. |
| `log_lifts` | "Bench, three sets of eight at 135" | Total weight, or what is on each side, in the unit the log is in unless the other is said. Sets that differ, warm-ups and drop sets go into one entry ("95 for 10 to warm up, then 135 for 8, 8 and 7"). Each exercise goes under push, pull, legs or shoulders by its name, which can be said in Turkish ("Göğüs presi, 40 kiloyla 3 set 8 tekrar"). No weight needed for chin-ups, pull-ups, dips and push-ups; on an assisted machine, say how much it helps. Sets that are logged already aren't saved twice; say "again" if you did them again. Answers with the estimated one-rep max, a new best, the gap to the goal. |
| `lift_progress` | "How's my bench going?" | Best set, change since the first session, distance to the goal. With a day ("What do I do on pull day?"): its exercises, biggest first, and your training note. "What should I train today?" is the next day of your split, or without one the day trained longest ago. |
| `exercise_setup` | "The smith machine's bar weighs 15" / "Next time 140 on the bench" / "My bench goal is 225" | What a machine weighs empty, what it is called, the weight for next time and the goal. The planned weight goes away by itself once you lift it. |
| `training_plan` | "My split is push, pull, legs" / "Add to my plan: no deadlifts" / "Next is legs, I swapped" | One text and one split, changed in place. |
| `log_event` | "I started creatine today" | Shown on the weight chart. A note about training ("Note for the gym: my lats are weak. Plan: chin-ups first") goes with the lifts, and the exercises after "plan" are listed as planned. "Note for the app" and other notes are only in the list. |
| `list_notes` | "Read me all my notes" / "What's on the app list?" | Every note with its number, by kind or by a word in it. |
| `fix_entry` | "That was four dates, not three" / "This morning was 168.2, not 168.6" / "That last set was 110" | Anything logged: a food, a weigh-in, a night, a gym set, a workout, a note. `last` is the latest food, `last weigh-in` and so on the others, or the number from the day's detail. A date moves it to another day. |
| `move_entries` | "Move that session to yesterday" / "Everything after 11 pm belongs to Thursday" | The gym session with its sets and training notes, or everything logged from a time on or up to one. Joins the session the other day has. |
| `remove_entry` | "Take the cookie off" / "Delete that note" | The same. Soft delete. A gym workout takes its sets with it. |
| `what_fits` | "What can I still have?" | Your own foods, protein first when you're short, skipping anything past a weekly limit. |
| `weekly_review` | "How was my week?" | With a verdict: 1 to 2 lb lost is right, two weeks in a row under 0.5 means trim 100 to 200 kcal, over 2 means add them. |
| `progress` | "How's my weight going?" | Trend, rate, the day each goal comes, and what you really burn, as a range until there are four weeks of data. |
| `set_phase` | "I'm cutting to 150, then maintenance at 2,100" / "It's for next September" / "I'm starting maintenance today" | The long plan and whether it is on time. Starting a phase switches the daily target. |
| `friend_message` | "The message for my friend" | Your exact format. Ask for the Spanish list and the model translates. |
| `set_targets` | "I'm in Calgary this week" / "Make the target 1,700" / "Four gym days a week" / "Show my weight in kilos" / "My day ends at 5 am" / "I'm 180 cm" / "Take my target away" | Time zones by city. Without a daily target, the day's total is said and shown alone; after about two weeks `progress` says what you burn, to choose one from. |
| `about_me` | (the model calls it at the start) | Rules, profile, targets, saved meals. |

## Up past midnight

With "my day ends at 5 am", everything until then counts for the evening before, and the answer names the
day. Logging the night ends the day sooner. If something still lands on the wrong day, "move everything
before 5 am to yesterday" puts it right.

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
