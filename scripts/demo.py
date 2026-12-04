"""The dashboard with a made-up person's log, as files any web server can hold.

    python scripts/demo.py                      writes web/demo.json, for /?demo on the Worker
    python scripts/demo.py --site ../demo-site  a whole folder that opens as the demo by itself

Sam doesn't exist. The log is written through the same tools a voice chat calls, day by day over ten weeks,
so the demo is what the app really says about such a log. The same seed gives the same file.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import shutil
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from calories import tools  # noqa: E402
from calories.service import Tracker  # noqa: E402
from calories.sqlite_store import SqliteStore  # noqa: E402

WEB = ROOT / "web"
LAST = date(2026, 3, 5)  # a Thursday, in the evening
DAYS = 72

LABELS = [  # name, kcal, amount, unit, protein, fat, carbs, fibre
    ("Rolled oats", 380, 100, "g", 13, 7, 60, 10), ("Skyr, plain", 62, 100, "g", 11, 0.2, 4, 0), ("Chicken breast, cooked", 165, 100, "g", 31, 3.6, 0, 0),
    ("Basmati rice, cooked", 130, 100, "g", 2.7, 0.3, 28, 0.4), ("Salmon fillet, baked", 206, 100, "g", 22, 12, 0, 0), ("Red lentil soup", 70, 100, "g", 4.5, 1.8, 9, 2.5),
    ("Egg", 72, 1, "piece", 6.3, 4.8, 0.4, 0), ("Rye bread", 110, 1, "piece", 3.5, 0.8, 20, 3.5), ("Apple", 95, 1, "piece", 0.5, 0.3, 25, 4.4),
    ("Peanut butter", 600, 100, "g", 25, 50, 14, 6), ("Whey protein", 120, 1, "piece", 24, 1.5, 3, 0), ("Dark chocolate", 580, 100, "g", 8, 42, 36, 11),
]
BREAKFASTS = [["Rolled oats, 80 g", "Skyr, plain, 200 g", "Apple, 1"], ["Egg, 3", "Rye bread, 2", "Peanut butter, 15 g"], ["Skyr, plain, 300 g", "Rolled oats, 50 g", "Peanut butter, 20 g"]]
LUNCHES = [["Chicken breast, cooked, 200 g", "Basmati rice, cooked, 250 g"], ["Red lentil soup, 500 g", "Rye bread, 2", "Egg, 2"], ["Chicken breast, cooked, 180 g", "Rye bread, 3", "Apple, 1"]]
DINNERS = [["Salmon fillet, baked, 190 g", "Basmati rice, cooked, 220 g"], ["Red lentil soup, 500 g", "Egg, 3", "Rye bread, 1"], ["Chicken breast, cooked, 220 g", "Basmati rice, cooked, 260 g"]]
OUT = [("Ramen with pork belly", 820, 34, 33, 92, 5), ("Falafel plate", 760, 24, 36, 82, 14), ("Two slices of pizza", 640, 26, 24, 78, 4), ("Burrito, chicken", 780, 42, 27, 88, 11)]
SPLIT = ["push", "pull", "legs", "upper body"]
SESSIONS = {  # exercise, the weight to start from, what it grows by in a round, sets, reps
    "push": [("bench press", 135, 2.5, 3, 8), ("incline dumbbell press", 45, 1.25, 3, 10), ("overhead press", 75, 1.25, 3, 8), ("triceps pushdown", 45, 1.25, 3, 12)],
    "pull": [("barbell row", 115, 2.5, 3, 8), ("lat pulldown", 110, 2.5, 3, 10), ("face pull", 35, 1, 3, 15), ("hammer curl", 25, 0.75, 3, 10)],
    "legs": [("squat", 165, 5, 3, 6), ("leg press", 270, 10, 3, 10), ("leg curl", 70, 2.5, 3, 12), ("calf raise", 90, 2.5, 3, 15)],
    "upper body": [("bench press", 130, 2.5, 3, 10), ("seated row", 110, 2.5, 3, 10), ("lateral raise", 15, 0.5, 3, 12), ("curl", 45, 1.25, 3, 10)],
}


def plates(weight: float, step: float = 5) -> float:
    return round(weight / step) * step


def build(seed: int = 7) -> dict:
    """Ten weeks of Sam's log, and what the dashboard gets for its last evening."""
    chance = random.Random(seed)
    store = SqliteStore()
    store.create_schema()
    now = datetime.now(timezone.utc)

    def at(day: date, hour: int, minute: int = 0) -> None:
        nonlocal now
        now = datetime(day.year, day.month, day.day, 5, 0, tzinfo=timezone.utc) + timedelta(hours=hour, minutes=minute)

    def call(name: str, /, **arguments) -> None:
        reply = asyncio.run(tools.call(Tracker(store, lambda: now), name, arguments))
        if reply.error:
            raise RuntimeError(f"{name} {arguments}: {reply.text}")

    first = LAST - timedelta(days=DAYS - 1)
    at(first, 9)
    call("set_targets", target_kcal=2050, protein_low=130, protein_high=160, goal_kg=77, gym_days=4, height_cm=182, day_ends=4)
    for name, kcal, amount, unit, protein, fat, carbs, fibre in LABELS:
        call("save_food", name=name, kcal=kcal, amount=amount, unit=unit, protein_g=protein, fat_g=fat, carbs_g=carbs, fibre_g=fibre)
    call("save_meal", name="Usual breakfast", items=[{"food": food} for food in BREAKFASTS[0]])
    call("training_plan", split=SPLIT, plan="Squats before anything else on leg day.\nGrip gives out first on pull day, so rows before pulldowns.")
    for name, machine, start in (("leg press", "45-degree sled", 0), ("squat", "barbell", 45), ("bench press", "barbell", 45)):
        call("exercise_setup", exercise=name, machine=machine, start_weight=start)
    call("exercise_setup", exercise="bench press", goal_weight=225)
    call("exercise_setup", exercise="squat", goal_weight=275)

    rounds = {day: 0 for day in SPLIT}
    step = 0
    for i in range(DAYS):
        day = first + timedelta(days=i)
        # The first week is mostly water; after it, a little over a pound a week.
        weight = 189 - 2.8 * min(i, 7) / 7 - 0.17 * max(0, i - 7) + chance.gauss(0, 0.55) + (1.4 if i in (19, 47) else 0)
        at(day, 7, chance.randint(20, 55))
        if chance.random() < 0.9 or day == LAST:
            call("log_weight", weight=round(weight, 1), kind="morning")
        if i > 34 and chance.random() < 0.93 or day == LAST:
            bed, up = 22 * 60 + 40 + chance.randint(0, 110), 6 * 60 + 40 + chance.randint(0, 70)
            call("log_sleep", asleep=f"{bed // 60 % 24:02d}:{bed % 60:02d}", awake=f"{up // 60:02d}:{up % 60:02d}", feel=chance.choice([3, 3, 4, 4, 4, 5, 2]))
        meals = [(8, chance.choice(BREAKFASTS)), (13, chance.choice(LUNCHES)), (19, chance.choice(DINNERS))]
        if day == LAST:  # an evening with most of the calories used and protein still to go
            meals = [(8, ["Rolled oats, 80 g", "Apple, 1", "Peanut butter, 20 g"]), (13, ["Red lentil soup, 450 g", "Rye bread, 3"])]
        for hour, foods in meals:
            at(day, hour, chance.randint(0, 40))
            if hour == 19 and chance.random() < 0.16:
                name, kcal, protein, fat, carbs, fibre = chance.choice(OUT)
                call("log_food", items=[{"food": name, "kcal": kcal, "likely_kcal": kcal - 90, "protein_g": protein, "fat_g": fat, "carbs_g": carbs, "fibre_g": fibre}])
            else:
                call("log_food", items=[{"food": food} for food in foods])
        if day == LAST:
            at(day, 16, 10)
            call("log_food", items=[{"food": "Slice of carrot cake", "kcal": 430, "likely_kcal": 380, "protein_g": 5, "fat_g": 22, "carbs_g": 52, "fibre_g": 2}])
        elif chance.random() < 0.75:
            at(day, 16, chance.randint(0, 50))
            call("log_food", items=[{"food": chance.choice(["Whey protein, 2", "Skyr, plain, 250 g", "Dark chocolate, 35 g", "Whey protein, 1"])}])
        if day.weekday() in (0, 1, 3, 5) and i not in (19, 20):
            kind = SPLIT[step % len(SPLIT)]
            step += 1
            minute = 0
            for name, start, grows, sets, reps in SESSIONS[kind]:
                at(day, 17, 30 + minute)
                top = start + grows * rounds[kind] + chance.choice([0, 0, 0, -2.5, 2.5])
                small = 2.5 if start < 60 else 5
                working = [{"weight": plates(top, small), "reps": reps - (1 if s == sets - 1 and chance.random() < 0.4 else 0)} for s in range(sets)]
                if start >= 100:
                    working.insert(0, {"weight": plates(top * 0.6), "reps": 10, "kind": "warm-up"})
                call("log_lifts", items=[{"exercise": name, "set_list": working}])
                minute += chance.randint(13, 19)
            rounds[kind] += 1
        elif chance.random() < 0.35:
            at(day, 18)
            call("log_workout", summary=chance.choice(["Walk, 40 min", "Bike, 30 min", "Run, 5 km", "Swim, 30 min"]), kcal_estimate=chance.choice([180, 240, 320]))
        at(day, 21)
        for when, text, about in (
            (0, "Started the cut", "body"), (3, "Started creatine, 5 g a day", "body"), (19, "A cold, no gym for two days", "body"), (46, "Wedding dinner, very salty", "body"),
            (60, "Elbows ache on pushdowns, go lighter", "training"), (66, "Colour the rest days on the calendar", "app"), (68, "Ask about the rowing class", "general"),
        ):
            if i == when:
                call("log_event", text=text, about=about)
        if i in (6, 27, 48, 69):
            call("log_waist", waist=round(95.5 - i * 0.055, 1))
    at(LAST, 20)
    call("set_phase", kind="cut", goal_weight=174, start=first.isoformat())
    call("set_phase", kind="maintain", kcal=2550, kcal_low=2450, kcal_high=2650, milestone_date="2026-07", milestone_name="Half marathon")
    call("exercise_setup", exercise="bench press", next_weight=165, next_sets=3, next_reps=8)
    call("exercise_setup", exercise="squat", next_weight=205, next_sets=3, next_reps=6)
    page = asyncio.run(Tracker(store, lambda: now).overview())
    page["last_backup"] = LAST.isoformat()
    store.close()
    return page


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--site", type=Path, help="write the whole demo as a folder of files")
    args = parser.parse_args()
    out = args.site or WEB
    if args.site:
        shutil.copytree(WEB, args.site, dirs_exist_ok=True)
        page = args.site / "index.html"
        html = page.read_text(encoding="utf-8").replace('<html lang="en">', '<html lang="en" data-demo>').replace('  <meta name="robots" content="noindex">\n', "")
        page.write_text(html, encoding="utf-8", newline="\n")
    text = json.dumps(build(), ensure_ascii=False, separators=(",", ":"))
    (out / "demo.json").write_text(text + "\n", encoding="utf-8", newline="\n")
    print(f"Wrote {out / 'demo.json'}, {len(text) // 1000} kB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
