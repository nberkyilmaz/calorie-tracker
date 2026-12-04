"""The tools the connector offers, described for the model that calls them.

The descriptions are written for a voice conversation: the model hears "three dates and
150 grams of the Liberté yoghurt" and has to know which tool takes that, and what to leave
to the server (the label arithmetic, the running total, the weekly limits).
"""

from __future__ import annotations

from typing import Any, Awaitable, Callable

from . import corrections, machines, moving, notes, phases, plan, waist
from .analytics import Targets
from .lifts import KINDS, classify, is_assisted
from .service import CLEARABLE, Reply, Tracker

DATE = {"type": "string", "description": "YYYY-MM-DD, 'today' or 'yesterday'. Leave out for today."}
NUMBER = {"type": "number"}

FOOD_ITEM = {
    "type": "object",
    "properties": {
        "food": {
            "type": "string",
            "description": (
                "What was eaten, as the owner said it, with the amount: 'Sukkary dates, 3', "
                "'Liberté 0% Greek yoghurt, 150 g', 'Chicken shawarma wrap, no sauce'."
            ),
        },
        "kcal": {
            "type": "number",
            "description": (
                "Calories. Round up when estimating. Leave out when the food is in the owner's list "
                "and grams or a count are given: the server works it out from the label. A number "
                "under the label is raised to the label."
            ),
        },
        "likely_kcal": {"type": "number", "description": "Your honest best guess, when kcal was rounded up on purpose."},
        "grams": {"type": "number", "description": "Weighed grams of what was eaten."},
        "gross_grams": {"type": "number", "description": "Weight on the tared plate with the bones, when the bones are weighed after eating."},
        "bone_grams": {"type": "number", "description": "The bones, weighed after eating: taken off gross_grams."},
        "count": {"type": "number", "description": "How many pieces, when counted rather than weighed."},
        "ml": {"type": "number", "description": "Millilitres, for drinks."},
        "protein_g": {**NUMBER, "description": "Grams of protein, when you can estimate it."},
        "fat_g": NUMBER,
        "carbs_g": NUMBER,
        "fibre_g": NUMBER,
        "place": {"type": "string", "description": "Restaurant or shop, when eating out: a dish saved with that place is used first."},
        "note": {"type": "string"},
    },
    "required": ["food"],
}

ENTRY_ID = {
    "type": "string",
    "description": (
        "'last' for the latest food, 'last weigh-in', 'last night', 'last set', 'last workout', 'last note' or 'last waist' for the others, "
        "or the number from day_summary with detail: '140' for a food, 'w16' for a weigh-in, 'g12' a gym set, 'g12.2' the second set in it."
    ),
}

PLATES = {
    "description": (
        "What is on one side, for a bar or a machine with plates: a number or a list ([45, 25]), in the owner's unit. The bar "
        "or the machine is added from what is saved for it, so don't add it yourself. 180 of plates in all is 90 a side."
    ),
    "anyOf": [{"type": "number"}, {"type": "array", "items": {"type": "number"}}],
}
SET_LIST = {
    "type": "array",
    "description": (
        "Set by set, when they differ: '30, 40 and 50 for 10' is three. Give warm-ups and drop sets their kind: a warm-up never "
        "counts towards a best."
    ),
    "items": {
        "type": "object",
        "properties": {
            "weight": NUMBER, "plates_per_side": PLATES, "reps": {"type": "integer"},
            "sets": {"type": "integer", "description": "How many of this one, 1 if left out."},
            "kind": {"type": "string", "enum": list(KINDS)},
        },
        "required": ["reps"],
    },
}
ABOUT = {
    "type": "string", "enum": list(notes.KINDS),
    "description": (
        "'body' shows on the weight chart, 'training' with the lifts. 'general' is for anything else, 'app' for something to "
        "change in this tracker: those two are only in the list of notes."
    ),
}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "log_food",
        "title": "Log food",
        "description": (
            "Log what the owner ate, one item per food. Use the owner's own words for the food. "
            "Returns the day's running total, what is left of the target, protein so far, and any "
            "weekly limit the food counts against: tell the owner those numbers."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "items": {"type": "array", "items": FOOD_ITEM, "minItems": 1},
                "date": DATE,
                "time": {"type": "string", "description": "HH:MM local time, if not now."},
            },
            "required": ["items"],
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False},
    },
    {
        "name": "log_meal",
        "title": "Log a saved meal",
        "description": "Log a meal saved with save_meal ('my usual breakfast') in one go. Returns the running total.",
        "inputSchema": {
            "type": "object",
            "properties": {"name": {"type": "string"}, "date": DATE, "time": {"type": "string"}},
            "required": ["name"],
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False},
    },
    {
        "name": "save_meal",
        "title": "Save a meal",
        "description": (
            "Save a meal the owner eats often so it can be logged in one go with log_meal: a name ('usual "
            "breakfast') and its items, as for log_food. Leave kcal out for foods in the owner's list. "
            "Saving the same name again replaces it."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"name": {"type": "string"}, "items": {"type": "array", "items": FOOD_ITEM, "minItems": 1}},
            "required": ["name", "items"],
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True},
    },
    {
        "name": "day_summary",
        "title": "Day so far",
        "description": (
            "The day's totals: calories against the target, what is left, protein, fat, carbs, fibre, "
            "the likely range, weigh-ins, sleep and exercise. With detail, lists everything logged that day with its "
            "number ([#140] a food, [#w16] a weigh-in), which fix_entry and remove_entry take."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"date": DATE, "detail": {"type": "boolean", "description": "List every item."}},
        },
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "find_food",
        "title": "Look up a food",
        "description": (
            "Look a food up in the owner's own list (labels they read out, and their rules of thumb). "
            "Give grams, a count or ml to get the calories for that amount. Use this before estimating "
            "anything packaged the owner has had before."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"query": {"type": "string"}, "grams": NUMBER, "count": NUMBER, "ml": NUMBER},
            "required": ["query"],
        },
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "save_food",
        "title": "Remember a label",
        "description": (
            "Save a food's numbers so it can be logged by weight or count later: when the owner reads "
            "out a label ('230 calories per 40 grams, 5 grams of protein'), or settles on a rule of "
            "thumb (basis 'estimate'). Saving the same name again updates it."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "kcal": {"type": "number", "description": "Calories for `amount` of `unit`."},
                "amount": {"type": "number"},
                "unit": {"type": "string", "enum": ["g", "ml", "piece"]},
                "protein_g": {**NUMBER, "description": "For the same amount."},
                "fat_g": NUMBER,
                "carbs_g": NUMBER,
                "fibre_g": NUMBER,
                "basis": {"type": "string", "enum": ["label", "estimate"]},
                "pieces_in_amount": {**NUMBER, "description": "How many pieces the amount is, if the label says."},
                "grams_in_amount": {**NUMBER, "description": "Grams in the amount, when the unit is pieces."},
                "notes": {"type": "string"},
                "place": {"type": "string", "description": "Restaurant, for a dish from one."},
            },
            "required": ["name", "kcal", "amount", "unit"],
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True},
    },
    {
        "name": "log_weight",
        "title": "Log a weigh-in",
        "description": (
            "Log a weigh-in. Morning weigh-ins (after the bathroom, before eating or drinking) are the "
            "ones the trend uses; anything else is 'daytime' or 'other'. One morning weigh-in counts per day: if the "
            "owner weighs again and that one should count ('after the bathroom it was 168.2'), log it with kind "
            "'morning' and it replaces the first. Returns the 7-day average and how it compares with the week before."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "weight": NUMBER,
                "unit": {"type": "string", "enum": ["lb", "kg"], "description": "Leave out for the owner's usual unit."},
                "kind": {"type": "string", "enum": ["morning", "daytime", "other"]},
                "date": DATE,
                "time": {"type": "string"},
                "note": {"type": "string"},
            },
            "required": ["weight"],
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False},
    },
    {
        "name": "log_waist",
        "title": "Log the waist",
        "description": (
            "Log a waist measurement, at the navel, every two to four weeks: slower than the scale and not moved by water. Says how "
            "it moved since the last one, the waist against the height and the BMI. Don't ask for it more often than that."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "waist": NUMBER,
                "unit": {"type": "string", "enum": ["cm", "in"], "description": "cm if left out."},
                "date": DATE,
                "note": {"type": "string"},
            },
            "required": ["waist"],
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True},
    },
    {
        "name": "log_sleep",
        "title": "Log sleep",
        "description": (
            "Log a night's sleep: when they fell asleep, when they woke up, and how rested they felt from 1 (awful) to 5 "
            "(great) ('slept from 1 to 8:30, felt like a 4'). Give hours instead when that is all they say, or along with "
            "the times when they were awake for part of it. A night belongs to the day they woke up, however late they "
            "went to bed. One night per day: calling this again for the same day changes it, and only what is given "
            "changes. Returns the average of the last week."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "asleep": {"type": "string", "description": "HH:MM, 24-hour: '01:00', '23:30'."},
                "awake": {"type": "string", "description": "HH:MM, 24-hour."},
                "hours": NUMBER,
                "feel": {"type": "integer", "description": "1 to 5. Leave out if they don't say."},
                "date": {**DATE, "description": "The day they woke up. Leave out for last night."},
                "note": {"type": "string"},
            },
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True},
    },
    {
        "name": "log_workout",
        "title": "Log exercise",
        "description": (
            "Log exercise: gym, soccer, walks, rides. It is never eaten back; the food target stays the same. A day has one "
            "gym session: what is said about it here and its sets from log_lifts go into the same one, in either order. "
            "Without times, its length comes from when the sets were logged."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "summary": {"type": "string", "description": "'Gym: legs', 'Soccer, 1 h', 'Walk 54 min'."},
                "kcal_estimate": {"type": "integer"},
                "details": {"type": "string", "description": "How it went, in words. Sets go in with log_lifts."},
                "start": {"type": "string", "description": "When it started, HH:MM, 24-hour, if they say."},
                "end": {"type": "string", "description": "When it ended, HH:MM, 24-hour, if they say."},
                "minutes": {**NUMBER, "description": "How long it took, if they say that instead."},
                "date": DATE,
            },
            "required": ["summary"],
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False},
    },
    {
        "name": "log_lifts",
        "title": "Log gym sets",
        "description": (
            "Log sets from the gym: exercise, sets, reps and weight ('bench, 3 sets of 8 at 135'). Each exercise is sorted "
            "into push, pull, legs or shoulders by its name, and all of a day's sets go into one gym session, whose name follows "
            "them. One item per exercise: when its sets differ, or some are warm-ups or drop sets, give them in set_list. Weight is "
            "the total on the bar or machine, in the owner's usual unit unless the other one is said; when they say what is on each "
            "side, give plates_per_side instead and the total is worked out. Leave the weight out for bodyweight chin-ups, pull-ups, dips and push-ups (or give what was "
            "added); for an assisted machine, say 'assisted' in the name and give the help as the weight. Returns the estimated one-rep max, any new best, and the distance to the owner's goal."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "items": {
                    "type": "array",
                    "minItems": 1,
                    "items": {
                        "type": "object",
                        "properties": {
                            "exercise": {"type": "string"},
                            "sets": {"type": "integer"},
                            "reps": {"type": "integer"},
                            "weight": NUMBER,
                            "plates_per_side": PLATES,
                            "kind": {"type": "string", "enum": list(KINDS), "description": "Leave out for working sets."},
                            "set_list": SET_LIST,
                            "unit": {"type": "string", "enum": ["lb", "kg"], "description": "Leave out for the owner's usual unit."},
                            "note": {"type": "string"},
                        },
                        "required": ["exercise"],
                    },
                },
                "date": DATE,
                "again": {
                    "type": "boolean",
                    "description": "Sets that are logged already are not saved twice. True when they really did the same ones a second time.",
                },
            },
            "required": ["items"],
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False},
    },
    {
        "name": "lift_progress",
        "title": "Gym progress",
        "description": (
            "Best sets and estimated one-rep max per lift, the change since the first session, and the gap to the "
            "owner's goal (such as a 225 lb bench). With day, what to do on push, pull, leg or shoulder day: its exercises "
            "from the biggest compound lift to the smallest, the best numbers for each, and the owner's training note. "
            "Day 'next' ('what should I train today?') is the next day of their split, or without one the day trained longest ago, "
            "and says how many gym days this week has. Says the weight planned for next time and the standing plan too."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "exercise": {"type": "string", "description": "One lift, or leave out for all."},
                "day": {"type": "string", "enum": ["next", "push", "pull", "legs", "shoulders", "chest", "back", "arms"]},
            },
        },
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "exercise_setup",
        "title": "Machine and next weight",
        "description": (
            "What is saved about one exercise: the machine it is done on, what the bar or machine weighs with no plates on it "
            "('the smith machine bar is 15 lb'; 0 when it isn't counted, like a leg press sled), the weight planned for next time "
            "('next time 140 on the bench') and the goal. Only what is given changes; with the exercise alone, says what is saved. "
            "The planned weight goes away by itself once it is lifted."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "exercise": {"type": "string"},
                "machine": {"type": "string", "description": "What it is called: 'smith machine', 'the plate-loaded row'."},
                "start_weight": {**NUMBER, "description": "What it weighs with no plates on it. 0 when that isn't counted."},
                "note": {"type": "string", "description": "Anything that stays true: seat height, how the stack reads."},
                "next_weight": {**NUMBER, "description": "Planned for next time, in total."},
                "next_plates_per_side": PLATES,
                "next_sets": {"type": "integer"},
                "next_reps": {"type": "integer"},
                "next_note": {"type": "string"},
                "goal_weight": {**NUMBER, "description": "The one-rep max they want to reach."},
                "unit": {"type": "string", "enum": ["lb", "kg"]},
                "clear": {"type": "array", "items": {"type": "string", "enum": list(machines.CLEARS)}},
            },
            "required": ["exercise"],
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True},
    },
    {
        "name": "training_plan",
        "title": "Training plan",
        "description": (
            "The owner's one standing plan: the split (the gym days in the order they go) and the rules and aims around it ('no "
            "jumping', 'grip is the weak spot'). It has no date and is changed in place. Without arguments, reads it and says "
            "which day is next. Giving plan replaces the whole text, so read it first and give all of it back with the change."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "plan": {"type": "string", "description": "The whole text."},
                "split": {
                    "type": "array", "items": {"type": "string"},
                    "description": "Every day in order, in their words: ['upper body', 'legs + shoulders', 'push', 'pull'].",
                },
                "next": {"type": "string", "description": "To say which day of the split is next, when they swapped or skipped one."},
                "clear": {"type": "array", "items": {"type": "string", "enum": ["plan", "split"]}},
            },
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True},
    },
    {
        "name": "list_notes",
        "title": "All notes",
        "description": (
            "Every note there is, newest first, each with its number ([#n5]) for fix_entry and remove_entry: to find one, read "
            "the list of things to change in this app, or merge and clear old ones. Long notes are cut unless full."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "about": {"type": "string", "enum": [*notes.KINDS, "old"], "description": "Only this kind. 'old' is from the imported log."},
                "search": {"type": "string", "description": "Words the note has in it."},
                "full": {"type": "boolean"},
            },
        },
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "log_event",
        "title": "Note something",
        "description": (
            "Note something that can move the scale or the appetite, so a jump on the weight chart has "
            "an explanation: started or stopped a supplement, a very salty meal, a late dinner, a cold, travel. With about 'training', a note on the gym instead (a weak point, the plan for "
            "the next session), shown with the lifts; name the exercises after the word 'Plan'. Anything else is 'general', and an idea "
            "for this tracker is 'app'. What stays true from session to session goes in training_plan, not here."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string"},
                "about": ABOUT,
                "date": DATE,
            },
            "required": ["text"],
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False},
    },
    {
        "name": "fix_entry",
        "title": "Correct anything logged",
        "description": (
            "Correct anything logged: a food, a weigh-in, a night, a gym set, a workout or a note. Give only what "
            "changes, whatever it is; date moves it to another day. For a food with new grams or a count and no kcal, "
            "the label is used again. Use this instead of logging it a second time."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "entry_id": ENTRY_ID,
                "food": {"type": "string"},
                "kcal": {**NUMBER, "description": "For a food, or a workout's estimate."},
                "grams": NUMBER,
                "count": NUMBER,
                "likely_kcal": NUMBER,
                "protein_g": NUMBER,
                "fat_g": NUMBER,
                "carbs_g": NUMBER,
                "fibre_g": NUMBER,
                "weight": {**NUMBER, "description": "For a weigh-in or a gym set. Grams of food go in grams."},
                "waist": {**NUMBER, "description": "For a waist measurement."},
                "unit": {"type": "string", "enum": ["lb", "kg", "cm", "in"]},
                "kind": {
                    "type": "string", "enum": ["morning", "daytime", "other", *KINDS],
                    "description": "For a weigh-in: morning, daytime or other. For a gym set: work, warm-up or drop.",
                },
                "exercise": {"type": "string", "description": "For a gym set."},
                "sets": {"type": "integer"},
                "reps": {"type": "integer"},
                "set": {"type": "integer", "description": "Which set of a gym entry whose sets differ, from 1. The last if left out."},
                "plates_per_side": PLATES,
                "set_list": {**SET_LIST, "description": "All the sets of a gym entry, in place of the ones it has."},
                "asleep": {"type": "string", "description": "For a night: HH:MM, 24-hour."},
                "awake": {"type": "string", "description": "For a night: HH:MM, 24-hour."},
                "hours": {**NUMBER, "description": "For a night."},
                "feel": {"type": "integer", "description": "For a night: 1 to 5."},
                "text": {"type": "string", "description": "A note's new text, or a workout's new summary."},
                "start": {"type": "string", "description": "For a workout: HH:MM, 24-hour."},
                "end": {"type": "string", "description": "For a workout: HH:MM, 24-hour."},
                "minutes": {**NUMBER, "description": "For a workout: how long it took."},
                "about": {**ABOUT, "description": "For a note: where it shows."},
                "date": {**DATE, "description": "Only to move it to another day: YYYY-MM-DD, 'today' or 'yesterday'."},
            },
            "required": ["entry_id"],
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True},
    },
    {
        "name": "remove_entry",
        "title": "Remove anything logged",
        "description": "Take out anything logged: a food, a weigh-in, a night, a gym set, a workout or a note.",
        "inputSchema": {
            "type": "object",
            "properties": {"entry_id": ENTRY_ID},
            "required": ["entry_id"],
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": True},
    },
    {
        "name": "move_entries",
        "title": "Move to another day",
        "description": (
            "Move several things at once to another day. Without after or before: the day's gym session, with all its sets and "
            "training notes. With after or before: everything logged from or up to that time (food, weigh-ins, sets, workouts, "
            "notes), such as what was logged past midnight. It joins the session the other day already has. For one thing, use fix_entry."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "to": {"type": "string", "description": "The day it belongs to: YYYY-MM-DD, 'today' or 'yesterday'."},
                "date": {**DATE, "description": "The day it is under now: YYYY-MM-DD, 'today' or 'yesterday'. Leave out for today."},
                "after": {"type": "string", "description": "HH:MM, 24-hour: what was logged at that time or later."},
                "before": {"type": "string", "description": "HH:MM, 24-hour: what was logged before that time."},
            },
            "required": ["to"],
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True},
    },
    {
        "name": "what_fits",
        "title": "What still fits",
        "description": (
            "Suggest portions of the owner's own foods that fit in what is left today, most protein per "
            "calorie first when protein is short. Skips foods past a weekly limit."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "kcal_left": {**NUMBER, "description": "Leave out to use what is left today."},
                "protein_short": {**NUMBER, "description": "Leave out to use today's protein against the target."},
            },
        },
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "weekly_review",
        "title": "Weekly review",
        "description": (
            "The week (Monday to Sunday) so far or a past week: average calories logged and likely, days "
            "over or well under, protein and fibre, the weekly weight average against the week before and the verdict on it "
            "(1 to 2 lb lost is right; two weeks in a row under 0.5 means trim 100 to 200 kcal; over 2 means add them), "
            "workouts, notes. Give the verdict as it is said here, don't suggest a change of your own."
        ),
        "inputSchema": {"type": "object", "properties": {"date": {**DATE, "description": "Any day in the week wanted."}}},
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "progress",
        "title": "Weight progress",
        "description": (
            "The weight trend: last weigh-in, 7-day average, smoothed trend, rate per week, when each goal "
            "comes at that rate, and the owner's real maintenance worked out from their own intake and morning "
            "weigh-ins, as a range that is still settling until there are four weeks of data."
        ),
        "inputSchema": {"type": "object", "properties": {}},
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "friend_message",
        "title": "End-of-day message",
        "description": (
            "The end-of-day message for the owner's friend, in their exact format, plus the list of "
            "what was eaten. If they ask for the list in Spanish, translate the food names yourself."
        ),
        "inputSchema": {"type": "object", "properties": {"date": DATE}},
        "annotations": {"readOnlyHint": True},
    },
    {
        "name": "set_targets",
        "title": "Change targets",
        "description": (
            "Change the daily calorie target, the protein range, the goal weight, the gym days a week, the unit for "
            "weights, the height, the hour the day ends or the time zone (a city works: 'Calgary'). To go without a target, or to start over, name it in clear."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "target_kcal": {"type": "integer"},
                "protein_low": NUMBER,
                "protein_high": NUMBER,
                "goal_kg": NUMBER,
                "gym_days": {"type": "integer", "description": "How many gym days a week to aim for."},
                "unit": {"type": "string", "enum": ["lb", "kg"]},
                "timezone": {"type": "string"},
                "height_cm": NUMBER,
                "day_ends": {
                    "type": "integer",
                    "description": "The hour a day ends, 0 to 9: 5 when what they do until 5 am counts for the evening before, 0 for midnight.",
                },
                "clear": {
                    "type": "array", "items": {"type": "string", "enum": list(CLEARABLE)}, "description": "Targets to remove.",
                },
            },
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True},
    },
    {
        "name": "set_phase",
        "title": "Cut and maintenance",
        "description": (
            "The long plan: a cut to a weight, then maintenance, each with a daily target of its own, and the date it is all for. "
            "Without arguments, says where they are in it and whether it is on time. Give kind and what changes. start 'today' "
            "begins a phase and switches the daily target to its own: only when they say they are switching."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": [phases.CUT, phases.MAINTAIN]},
                "start": {"type": "string", "description": "When it began: 'today' or YYYY-MM-DD. Leave out for one that comes later."},
                "goal_weight": {**NUMBER, "description": "For a cut, the weight it ends at; for maintenance, the one to hold."},
                "unit": {"type": "string", "enum": ["lb", "kg"]},
                "kcal": {"type": "integer", "description": "Its daily target."},
                "kcal_low": {"type": "integer", "description": "The range around it that is fine."},
                "kcal_high": {"type": "integer"},
                "milestone_date": {"type": "string", "description": "The date it is for: YYYY-MM-DD, or YYYY-MM when only the month is known."},
                "milestone_name": {"type": "string"},
                "clear": {"type": "array", "items": {"type": "string", "enum": ["phases", "milestone"]}},
            },
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True},
    },
    {
        "name": "about_me",
        "title": "Rules and profile",
        "description": "The owner's logging rules, profile and targets. Read this at the start of a new conversation about food.",
        "inputSchema": {"type": "object", "properties": {}},
        "annotations": {"readOnlyHint": True},
    },
]


# Tools and fields that belong to a part of the log not everyone keeps.
EXTRA_TOOLS = {
    "exercise_setup": "gym", "training_plan": "gym", "log_lifts": "gym", "lift_progress": "gym", "log_workout": "gym", "log_sleep": "sleep", "friend_message": "friend",
}
EXTRA_FIELDS = {
    "fix_entry": {"gym": ("exercise", "sets", "reps", "set", "plates_per_side", "set_list", "start", "end", "minutes"), "sleep": ("asleep", "awake", "hours", "feel")},
    "set_targets": {"gym": ("gym_days",)},
}


def offered(targets: Targets) -> list[dict[str, Any]]:
    """The tools for this person: fewer to choose from is easier on the model and quicker by voice."""
    out = []
    for tool in TOOLS:
        if EXTRA_TOOLS.get(tool["name"], "") not in ("", *targets.extras):
            continue
        hidden = {
            name for extra, names in EXTRA_FIELDS.get(tool["name"], {}).items() if extra not in targets.extras for name in names
        }
        if hidden:
            schema = tool["inputSchema"]
            fields = {name: field for name, field in schema["properties"].items() if name not in hidden}
            tool = {**tool, "inputSchema": {**schema, "properties": fields}}
        out.append(tool)
    return out


class ToolError(Exception):
    """Bad arguments: reported to the model as a tool error it can correct."""


def _number(args: dict[str, Any], key: str) -> float | None:
    value = args.get(key)
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        raise ToolError(f"{key} should be a number, not {value!r}")


def _required(args: dict[str, Any], key: str) -> Any:
    if args.get(key) in (None, ""):
        raise ToolError(f"{key} is required")
    return args[key]


async def call(tracker: Tracker, name: str, args: dict[str, Any]) -> Reply:
    handler = HANDLERS.get(name)
    if handler is None:
        raise KeyError(name)
    return await handler(tracker, args or {})


NUMERIC_ITEM_KEYS = (
    "kcal", "likely_kcal", "grams", "gross_grams", "bone_grams", "count", "ml", "protein_g", "fat_g", "carbs_g", "fibre_g",
)


def _items(a: dict[str, Any]) -> list[dict[str, Any]]:
    items = _required(a, "items")
    if not isinstance(items, list):
        raise ToolError("items should be a list of foods")
    cleaned = []
    for item in items:
        if isinstance(item, str):
            item = {"food": item}
        if not isinstance(item, dict) or not item.get("food"):
            raise ToolError("each item should be an object with at least 'food'")
        for key in NUMERIC_ITEM_KEYS:
            item[key] = _number(item, key)
        cleaned.append({k: v for k, v in item.items() if v is not None})
    return cleaned


def _one_set(said: dict[str, Any], name: str, whole: dict[str, Any], bare: bool = False) -> dict[str, Any]:
    """A set's numbers, checked. What it doesn't say is as for the whole exercise. `bare`: it may have no weight at all."""
    weight, reps, sets = _number(said, "weight"), _number(said, "reps"), _number(said, "sets")
    side = said.get("plates_per_side")
    if weight is None and side is None:
        weight, side = _number(whole, "weight"), whole.get("plates_per_side")
    if side is not None:
        side = [_number({"plates_per_side": plate}, "plates_per_side") for plate in (side if isinstance(side, list) else [side])]
        if None in side or min(side, default=0) < 0:
            raise ToolError(f"{name}: plates_per_side is what is on one side, such as 45 or [45, 25]")
        weight = None
    kind = classify(name)
    if weight is None and side is None and kind and kind.bodyweight and not is_assisted(name):
        weight = 0.0
    if reps is None:
        reps = _number(whole, "reps")
    if weight is None and side is None and not bare or reps is None or reps < 1 or (weight or 0) < 0:
        raise ToolError(f"{name}: reps and weight are needed")
    label = said.get("kind") or whole.get("kind")
    if label not in (None, "", *KINDS):
        raise ToolError(f"{name}: kind is {', '.join(KINDS)}")
    return {"weight": weight, "plates_per_side": side, "reps": int(reps), "sets": max(1, int(sets or 1)), "kind": label or None}


def _sets(said: Any, name: str, whole: dict[str, Any], bare: bool = False) -> list[dict[str, Any]]:
    if not said:
        return []
    if not isinstance(said, list) or not all(isinstance(one, dict) for one in said):
        raise ToolError(f"{name}: set_list is a list of sets, each with its reps and weight")
    return [_one_set(one, name, whole, bare) for one in said]


async def _log_lifts(t: Tracker, a: dict[str, Any]) -> Reply:
    items = _required(a, "items")
    if not isinstance(items, list):
        raise ToolError("items should be a list of lifts")
    cleaned = []
    for item in items:
        if not isinstance(item, dict) or not item.get("exercise"):
            raise ToolError("each lift needs an exercise")
        name = str(item["exercise"])
        listed = _sets(item.get("set_list"), name, item)
        cleaned.append({**item, **({"set_list": listed} if listed else {"set_list": None, **_one_set(item, name, {})})})
    return await t.log_lifts(cleaned, a.get("date"), bool(a.get("again")))


async def _log_food(t: Tracker, a: dict[str, Any]) -> Reply:
    return await t.log_food(_items(a), a.get("date"), a.get("time"))


async def _save_food(t: Tracker, a: dict[str, Any]) -> Reply:
    return await t.save_food(
        str(_required(a, "name")),
        _number(a, "kcal") if a.get("kcal") is not None else _required(a, "kcal"),
        _number(a, "amount") if a.get("amount") is not None else _required(a, "amount"),
        str(_required(a, "unit")),
        protein_g=_number(a, "protein_g"),
        fat_g=_number(a, "fat_g"),
        carbs_g=_number(a, "carbs_g"),
        fibre_g=_number(a, "fibre_g"),
        basis=a.get("basis") or "label",
        pieces_in_amount=_number(a, "pieces_in_amount"),
        grams_in_amount=_number(a, "grams_in_amount"),
        notes=a.get("notes"),
        place=a.get("place"),
    )


FIX_NUMBERS = (
    "kcal", "grams", "count", "likely_kcal", "protein_g", "fat_g", "carbs_g", "fibre_g", "weight", "sets", "reps", "hours", "feel",
    "minutes", "set", "waist",
)
FIX_LISTS = ("plates_per_side", "set_list")
FIX_WORDS = ("about", "food", "unit", "kind", "exercise", "asleep", "awake", "text", "start", "end", "date")


async def _fix_entry(t: Tracker, a: dict[str, Any]) -> Reply:
    changes = {key: _number(a, key) for key in FIX_NUMBERS}
    changes.update({key: a.get(key) or None for key in FIX_WORDS})
    changes["set_list"] = _sets(a.get("set_list"), "the entry", {}, bare=True) or None
    if a.get("plates_per_side") is not None:
        changes["plates_per_side"] = _one_set({"plates_per_side": a["plates_per_side"], "reps": 1}, "the entry", {})["plates_per_side"]
    return await corrections.fix(t, _required(a, "entry_id"), changes)


def _listed(said: Any) -> list[str]:
    return [said] if isinstance(said, str) else list(said or [])


async def _exercise_setup(t: Tracker, a: dict[str, Any]) -> Reply:
    name = str(_required(a, "exercise"))
    changes = {key: _number(a, key) for key in ("start_weight", "next_weight", "next_sets", "next_reps", "goal_weight")}
    changes.update({key: a.get(key) for key in ("machine", "note", "next_note", "unit")})
    if a.get("next_plates_per_side") is not None:
        changes["next_plates_per_side"] = _one_set({"plates_per_side": a["next_plates_per_side"], "reps": 1}, name, {})["plates_per_side"]
    changes = {key: value for key, value in changes.items() if value is not None}
    if clear := _listed(a.get("clear")):
        changes["clear"] = clear
    return await machines.setup(t, name, changes)


HANDLERS: dict[str, Callable[[Tracker, dict[str, Any]], Awaitable[Reply]]] = {
    "log_food": _log_food,
    "log_meal": lambda t, a: t.log_meal(str(_required(a, "name")), a.get("date"), a.get("time")),
    "save_meal": lambda t, a: t.save_meal(str(_required(a, "name")), _items(a)),
    "day_summary": lambda t, a: t.day_summary(a.get("date"), bool(a.get("detail"))),
    "find_food": lambda t, a: t.find_food(str(_required(a, "query")), _number(a, "grams"), _number(a, "count"), _number(a, "ml")),
    "save_food": _save_food,
    "log_weight": lambda t, a: t.log_weight(
        _number(a, "weight") if a.get("weight") is not None else _required(a, "weight"),
        a.get("unit"), a.get("kind"), a.get("date"), a.get("time"), a.get("note"),
    ),
    "log_waist": lambda t, a: waist.log_waist(
        t, _number(a, "waist") if a.get("waist") is not None else _required(a, "waist"), a.get("unit"), a.get("date"), a.get("note"),
    ),
    "set_phase": lambda t, a: phases.set_phase(
        t, a.get("kind"), a.get("start"), _number(a, "goal_weight"), a.get("unit"), _number(a, "kcal"), _number(a, "kcal_low"),
        _number(a, "kcal_high"), a.get("milestone_date"), a.get("milestone_name"), _listed(a.get("clear")),
    ),
    "log_sleep": lambda t, a: t.log_sleep(
        a.get("asleep") or None, a.get("awake") or None, _number(a, "hours"), _number(a, "feel"), a.get("date"), a.get("note"),
    ),
    "log_workout": lambda t, a: t.log_workout(
        str(_required(a, "summary")),
        int(_number(a, "kcal_estimate")) if a.get("kcal_estimate") is not None else None,
        a.get("details"), a.get("date"), a.get("start") or None, a.get("end") or None, _number(a, "minutes"),
    ),
    "log_lifts": _log_lifts,
    "lift_progress": lambda t, a: t.lift_progress(a.get("exercise"), a.get("day")),
    "exercise_setup": _exercise_setup,
    "training_plan": lambda t, a: plan.training_plan(t, a.get("plan"), a.get("split"), a.get("next"), _listed(a.get("clear"))),
    "list_notes": lambda t, a: notes.list_notes(t, a.get("about"), a.get("search"), bool(a.get("full"))),
    "log_event": lambda t, a: t.log_event(str(_required(a, "text")), a.get("date"), a.get("about")),
    "fix_entry": _fix_entry,
    "remove_entry": lambda t, a: corrections.remove(t, _required(a, "entry_id")),
    "move_entries": lambda t, a: moving.move(t, _required(a, "to"), a.get("date"), a.get("after") or None, a.get("before") or None),
    "what_fits": lambda t, a: t.what_fits(_number(a, "kcal_left"), _number(a, "protein_short")),
    "weekly_review": lambda t, a: t.weekly_review(a.get("date")),
    "progress": lambda t, a: t.progress(),
    "friend_message": lambda t, a: t.friend_message(a.get("date")),
    "set_targets": lambda t, a: t.set_targets(
        int(_number(a, "target_kcal")) if a.get("target_kcal") is not None else None,
        _number(a, "protein_low"), _number(a, "protein_high"), _number(a, "goal_kg"), a.get("timezone"),
        int(_number(a, "gym_days")) if a.get("gym_days") is not None else None, a.get("unit"),
        _listed(a.get("clear")),
        _number(a, "height_cm"), int(_number(a, "day_ends")) if a.get("day_ends") not in (None, "") else None,
    ),
    "about_me": lambda t, a: t.about(),
}

assert set(HANDLERS) == {tool["name"] for tool in TOOLS}
