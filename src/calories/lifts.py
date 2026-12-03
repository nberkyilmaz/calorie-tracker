"""Which gym day an exercise belongs to, and how big a lift it is.

Push, pull and legs, each from the biggest compound lift down to the smallest isolation one:
the order to train them in, and the order they are shown in.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from .analytics import estimated_max

DAYS = ("push", "pull", "legs", "other")


@dataclass(frozen=True)
class Exercise:
    name: str
    day: str
    pattern: str
    compound: bool = False
    bodyweight: bool = False
    generic: bool = False  # too loose to look for in free text: "row", "curl"


_CATALOGUE = [
    # Push: chest, shoulders, triceps.
    Exercise("bench press", "push", r"(?:barbell |flat )?bench ?press(?:es)?", True),
    Exercise("incline press", "push", r"incline (?:[\w-]+ ){0,2}press(?:es)?", True),
    Exercise("overhead press", "push", r"(?:overhead|shoulder|military|arnold) press(?:es)?|\bohp\b", True),
    Exercise("dumbbell press", "push", r"(?:dumbbell|db) (?:bench )?press(?:es)?", True),
    Exercise("chest press", "push", r"(?:machine )?chest press(?:es)?|decline (?:[\w-]+ ){0,2}press(?:es)?", True),
    Exercise("close-grip bench press", "push", r"close[- ]grip (?:bench )?press(?:es)?", True),
    Exercise("dip", "push", r"\bdips?\b", True, bodyweight=True),
    Exercise("push-up", "push", r"push[- ]?ups?", True, bodyweight=True),
    Exercise("press", "push", r"\bpress(?:es)?\b", True, generic=True),
    Exercise("chest fly", "push", r"(?:cable |chest |dumbbell |pec )?fl(?:y|ys|ies|yes)\b|pec dec?k", generic=False),
    Exercise("upright row", "push", r"upright rows?"),
    Exercise("lateral raise", "push", r"(?:lateral|side) raises?"),
    Exercise("front raise", "push", r"front raises?"),
    Exercise("triceps pushdown", "push", r"(?:triceps? |rope |cable )*(?:push|press)[- ]?downs?"),
    Exercise("overhead triceps extension", "push", r"(?:overhead )?triceps? extensions?"),
    Exercise("triceps kickback", "push", r"(?:triceps? )?kick[- ]?backs?"),
    Exercise("skull crusher", "push", r"skull[- ]?crushers?"),
    # Pull: back, rear shoulders, biceps.
    Exercise("deadlift", "pull", r"dead ?lifts?", True),
    Exercise("chin-up", "pull", r"chin[- ]?ups?", True, bodyweight=True),
    Exercise("pull-up", "pull", r"pull[- ]?ups?", True, bodyweight=True),
    Exercise("barbell row", "pull", r"(?:barbell|bent[- ]over|pendlay) rows?", True),
    Exercise("T-bar row", "pull", r"t[- ]?bar rows?", True),
    Exercise("lat pulldown", "pull", r"(?:lat(?:eral)? )?pull[- ]?downs?", True),
    Exercise("seated row", "pull", r"(?:seated|cable|machine) (?:cable )?rows?", True),
    Exercise("dumbbell row", "pull", r"(?:dumbbell|db|one[- ]arm) rows?", True),
    Exercise("row", "pull", r"\brows?\b", True, generic=True),
    Exercise("straight-arm pulldown", "pull", r"straight[- ]arm pull[- ]?downs?|pull[- ]?overs?"),
    Exercise("shrug", "pull", r"\bshrugs?\b"),
    Exercise("face pull", "pull", r"face pulls?"),
    Exercise("rear delt fly", "pull", r"(?:rear[- ]delt|reverse) (?:fl(?:y|ys|ies|yes)|raises?)"),
    Exercise("barbell curl", "pull", r"(?:barbell|ez[- ]bar|bicep|biceps) curls?"),
    Exercise("preacher curl", "pull", r"(?:[\w-]+ )?preacher curls?"),
    Exercise("curl", "pull", r"\bcurls?\b", generic=True),
    Exercise("hammer curl", "pull", r"(?:rope |cable )?hammer curls?"),
    Exercise("wrist curl", "pull", r"wrist curls?|farmer'?s? (?:walk|carry|carries)"),
    # Legs.
    Exercise("squat", "legs", r"(?:back |front |barbell )?squats?", True),
    Exercise("leg press", "legs", r"leg press(?:es)?", True),
    Exercise("romanian deadlift", "legs", r"(?:romanian|stiff[- ]leg(?:ged)?) dead ?lifts?|\brdls?\b", True),
    Exercise("hack squat", "legs", r"(?:hack|goblet|smith) squats?", True),
    Exercise("hip thrust", "legs", r"hip thrusts?|glute bridges?", True),
    Exercise("lunge", "legs", r"(?:bulgarian )?split squats?|lunges?|step[- ]ups?", True),
    Exercise("back extension", "legs", r"(?:back|hyper)[- ]?extensions?|good mornings?"),
    Exercise("leg extension", "legs", r"leg extensions?"),
    Exercise("leg curl", "legs", r"(?:leg|hamstring) curls?"),
    Exercise("hip abduction", "legs", r"(?:hip )?(?:ab|ad)duct(?:ion|or)s?"),
    Exercise("calf raise", "legs", r"cal(?:f|ves) (?:raise|press)(?:s|es)?"),
]
_COMPILED = [(re.compile(e.pattern, re.I), e, rank) for rank, e in enumerate(_CATALOGUE)]
_RANK = {e.name: rank for rank, e in enumerate(_CATALOGUE)}

# How a note about training starts, whoever wrote it: it belongs with the lifts, not on the weight chart.
TRAINING_NOTE = re.compile(r"^\s*(?:training|gym|workout|lifting)\s+(?:note|plan|focus)s?\s*[:.,-]*\s*", re.I)
PLAN = re.compile(r"\bplan(?:s|ned)?\b", re.I)


def classify(name: str) -> Exercise | None:
    """The exercise a logged name is about: the longest match, so 'leg curl' isn't a curl."""
    best, width = None, 0
    for pattern, exercise, _ in _COMPILED:
        for match in pattern.finditer(name):
            if match.end() - match.start() > width:
                best, width = exercise, match.end() - match.start()
    return best


def mentioned(text: str) -> list[Exercise]:
    """The exercises free text names, in its order, each once."""
    spans = [
        (match.start(), match.end(), exercise)
        for pattern, exercise, _ in _COMPILED
        for match in pattern.finditer(text)
    ]
    taken: list[tuple[int, int, Exercise]] = []
    for start, end, exercise in sorted(spans, key=lambda s: (s[0] - s[1], s[0])):
        if all(end <= a or start >= b for a, b, _ in taken):
            taken.append((start, end, exercise))
    return list(dict.fromkeys(e for _, _, e in sorted(taken, key=lambda s: s[0]) if not e.generic))


# The days a gym session says it was, then the other names people give one.
_DAY_WORDS = [("push", "Push", r"\bpush\b"), ("pull", "Pull", r"\bpull\b"), ("legs", "Legs", r"\blegs?\b")]
_OTHER_GYM = [
    ("Full", r"\bfull[- ]body\b"), ("Upper", r"\bupper\b"), ("Lower", r"\blower\b"), ("Arms", r"\barms?\b|\bbiceps?\b|\btriceps?\b"),
    ("Back", r"\bback\b"), ("Chest", r"\bchest\b"), ("Delts", r"\bshoulders?\b"), ("Core", r"\bcore\b|\babs\b"),
]
_CARDIO = [
    ("Walk", r"walk"), ("Run", r"\brun|jog"), ("Bike", r"bike|cycl|spin"), ("Swim", r"swim"), ("Soccer", r"soccer|football"),
    ("Hike", r"hik(?:e|ing)"), ("Yoga", r"yoga|stretch"), ("Tennis", r"tennis"), ("Bowling", r"bowling"), ("Skate", r"skat"),
]


def gym_parts(summary: str) -> list[str]:
    """The gym sessions in a workout's summary ('Gym: arms, 1 h; Walk, 30 min' has one)."""
    return [part.strip() for part in summary.split(";") if part.strip().lower().startswith("gym")]


def _gym_labels(part: str, details: str, sets: list[dict[str, Any]]) -> list[str]:
    if named := [label for _, label, pattern in _DAY_WORDS if re.search(pattern, part, re.I)]:
        return named
    logged = [classify(name) for name in {row["exercise"] for row in sets}]
    votes = Counter()
    for exercise in [e for e in logged if e] or []:
        votes[exercise.day] += 2 if exercise.compound else 1
    if not votes:
        if other := next((label for label, pattern in _OTHER_GYM if re.search(pattern, part, re.I)), None):
            return [other]
        for exercise in mentioned(details):
            votes[exercise.day] += 2 if exercise.compound else 1
    return [votes.most_common(1)[0][0].capitalize()] if votes else ["Gym"]


def _cardio_label(part: str) -> str:
    found = [(m.start(), label) for label, pattern in _CARDIO if (m := re.search(pattern, part, re.I))]
    return min(found)[1] if found else "Other"


def training_week(
    workouts: list[dict[str, Any]], sets: list[dict[str, Any]], last: dict[str, str], today: date, goal: int
) -> dict[str, Any]:
    """This week and last week, day by day, and which of push, pull and legs is next: the one
    trained longest ago, so that a missed day moves the order along instead of breaking it."""
    def day_of(when: date) -> dict[str, Any]:
        key = when.isoformat()
        done = [w for w in workouts if w["date"] == key]
        lifted = [s for s in sets if s["date"] == key]
        gym: list[str] = []
        cardio: list[str] = []
        for workout in done:
            for part in workout["summary"].split(";"):
                if part.strip().lower().startswith("gym"):
                    gym += _gym_labels(part, workout.get("details") or "", lifted)
                elif part.strip():
                    cardio.append(_cardio_label(part))
        if lifted and not gym:
            gym = _gym_labels("", "", lifted)
        return {"date": key, "gym": list(dict.fromkeys(gym)), "cardio": list(dict.fromkeys(cardio))}

    weeks = []
    monday = today - timedelta(days=today.weekday())
    for start in (monday, monday - timedelta(days=7)):
        days = [day_of(start + timedelta(days=i)) for i in range(7)]
        weeks.append({"start": start.isoformat(), "days": days, "gym_days": sum(1 for d in days if d["gym"])})
    following = min(("push", "pull", "legs"), key=lambda d: last.get(d, "")) if last else None
    return {"goal": goal, "weeks": weeks, "next": {"day": following, "last": last.get(following)} if following else None}


def is_assisted(name: str) -> bool:
    return "assisted" in name.lower() and "unassisted" not in name.lower()


def set_max(name: str, weight: float, reps: int) -> float | None:
    """The one-rep max a set suggests. None without a real load: bodyweight, or a machine that helps."""
    return None if is_assisted(name) or weight <= 0 else estimated_max(weight, reps)


def strength(name: str, weight: float, reps: int) -> tuple[float, float]:
    """Sorts sets of one lift: heavier and more is better, and less help is better."""
    return (-weight, reps) if is_assisted(name) else (estimated_max(weight, reps) if weight > 0 else 0, reps)


def describe_set(name: str, weight: float, reps: int) -> str:
    if is_assisted(name):
        return f"{reps} reps with {weight:g} lb of help"
    return f"{weight:g} lb x {reps}" if weight > 0 else f"{reps} reps at bodyweight"


def set_line(name: str, sets: int, reps: int, weight: float) -> str:
    """One logged set, as it stands in the workout's details: 'bench press 3 x 8 at 135 lb'."""
    if is_assisted(name):
        return f"{name} {sets} x {reps} with {weight:g} lb of help"
    return f"{name} {sets} x {reps} at " + (f"{weight:g} lb" if weight > 0 else "bodyweight")


def order(lift: dict[str, Any]) -> tuple:
    """Day by day, the biggest compound lift first; unknown exercises after the known ones."""
    exercise = classify(lift["name"])
    return (
        DAYS.index(lift["day"]),
        _RANK[exercise.name] if exercise else len(_CATALOGUE),
        -(lift.get("estimated_max") or 0),
        lift["name"],
    )


def training_notes(events: list[dict[str, Any]], limit: int = 3) -> list[dict[str, str]]:
    """The latest notes about training, newest first, without their 'Training note:' opening."""
    out = []
    for event in sorted(events, key=lambda e: e["date"], reverse=True):
        if TRAINING_NOTE.match(event["text"]):
            text = TRAINING_NOTE.sub("", event["text"], count=1).strip()
            out.append({"date": event["date"], "text": text[:1].upper() + text[1:]})
    return out[:limit]


def build(
    sets: list[dict[str, Any]],
    goals: dict[str, float],
    workouts: list[dict[str, Any]],
    notes: list[dict[str, str]],
) -> dict[str, Any]:
    """Every lift by day, biggest first: the logged ones, the ones a workout only names, and the
    ones a goal or a training plan names that have no sets yet."""
    by_lift: dict[str, list[dict[str, Any]]] = {}
    for row in sets:
        by_lift.setdefault(row["exercise"], []).append(row)

    lifts: list[dict[str, Any]] = []
    covered: set[str] = set()

    def add(name: str, **data: Any) -> None:
        exercise = classify(name)
        if exercise:
            covered.add(exercise.name)
        lifts.append({"name": name, "day": exercise.day if exercise else "other", "goal": goals.get(name), **data})

    for name, rows in by_lift.items():
        def best_of(some: list[dict[str, Any]], lift: str = name) -> dict[str, Any]:
            # The latest one, when two are equal.
            return max(some, key=lambda r: (strength(lift, r["weight_lb"], int(r["reps"])), r["date"]))

        top = best_of(rows)
        dates = sorted({r["date"] for r in rows})
        value = set_max(name, top["weight_lb"], int(top["reps"]))
        change = None
        if len(dates) > 1 and value is not None:
            # Best set against best set: the order within a session says nothing.
            first, last = (best_of([r for r in rows if r["date"] == d]) for d in (dates[0], dates[-1]))
            maxes = [set_max(name, r["weight_lb"], int(r["reps"])) for r in (first, last)]
            if None not in maxes:
                change = round(maxes[1] - maxes[0], 1)
        add(
            name, status="logged", best_weight=top["weight_lb"], best_reps=int(top["reps"]), best_date=top["date"],
            last_date=dates[-1], estimated_max=round(value, 1) if value is not None else None,
            best_text=describe_set(name, top["weight_lb"], int(top["reps"])), assisted=is_assisted(name),
            sessions=len(dates), change=change,
        )
    for name in goals:
        if name not in by_lift:
            add(name, status="goal", estimated_max=None)

    gym = [w for w in workouts if gym_parts(w["summary"])]
    for workout in sorted(gym, key=lambda w: w["date"], reverse=True):
        for exercise in mentioned(f"{workout['summary']}. {workout.get('details') or ''}"):
            if exercise.name not in covered:
                add(exercise.name, status="in words", last_date=workout["date"], estimated_max=None)
    for note in notes:
        if plan := PLAN.search(note["text"]):
            for exercise in mentioned(note["text"][plan.end():]):
                if exercise.name not in covered:
                    add(exercise.name, status="planned", estimated_max=None)

    # When each day was last trained: a curl at the end of push day doesn't make it a pull day.
    last: dict[str, str] = {}
    for lift in lifts:
        exercise = classify(lift["name"])
        if lift.get("last_date") and exercise and exercise.compound:
            last[lift["day"]] = max(last.get(lift["day"], ""), lift["last_date"])
    for workout in gym:
        for day, _, pattern in _DAY_WORDS:
            if any(re.search(pattern, part, re.I) for part in gym_parts(workout["summary"])):
                last[day] = max(last.get(day, ""), workout["date"])
    return {"lifts": sorted(lifts, key=order), "last": last, "notes": notes}
