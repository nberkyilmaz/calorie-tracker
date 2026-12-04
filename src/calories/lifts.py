"""Which gym day an exercise belongs to, and how big a lift it is.

Push, pull, legs and shoulders, each from the biggest compound lift down to the smallest isolation
one: the order to train them in, and the order they are shown in.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, timedelta
from functools import lru_cache
from typing import Any

from .analytics import estimated_max, lift_name, load_text

DAYS = ("push", "pull", "legs", "shoulders", "other")
_MAIN_MUSCLE = {"push": "chest", "pull": "back", "legs": "legs", "shoulders": "shoulders", "other": "core"}
_ARMS = {
    **dict.fromkeys(("close-grip bench press", "triceps pushdown", "overhead triceps extension", "triceps kickback", "skull crusher"), "triceps"),
    **dict.fromkeys(("barbell curl", "preacher curl", "curl", "hammer curl", "wrist curl"), "biceps"),
}


@dataclass(frozen=True)
class Exercise:
    name: str
    day: str
    pattern: str
    compound: bool = False
    bodyweight: bool = False
    generic: bool = False  # too loose to look for in free text: "row", "curl"

    @property
    def muscle(self) -> str:
        return _ARMS.get(self.name) or _MAIN_MUSCLE[self.day]


_CATALOGUE = [
    # Push: chest and triceps.
    Exercise("bench press", "push", r"(?:barbell |flat )?bench ?press(?:es)?", True),
    Exercise("incline press", "push", r"incline (?:[\w-]+ ){0,2}press(?:es)?", True),
    Exercise("dumbbell press", "push", r"(?:dumbbell|db) (?:bench )?press(?:es)?", True),
    Exercise("chest press", "push", r"(?:machine )?chest press(?:es)?|decline (?:[\w-]+ ){0,2}press(?:es)?", True),
    Exercise("close-grip bench press", "push", r"close[- ]grip (?:bench )?press(?:es)?", True),
    Exercise("dip", "push", r"\bdips?\b", True, bodyweight=True),
    Exercise("push-up", "push", r"push[- ]?ups?", True, bodyweight=True),
    Exercise("press", "push", r"\bpress(?:es)?\b", True, generic=True),
    Exercise("chest fly", "push", r"(?:cable |chest |dumbbell |pec )?fl(?:y|ys|ies|yes)\b|pec dec?k", generic=False),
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
    Exercise("glute kickback", "legs", r"glute kick[- ]?backs?"),
    Exercise("calf raise", "legs", r"cal(?:f|ves) (?:raise|press)(?:s|es)?"),
    # Shoulders. The rear ones are trained with the back.
    Exercise("overhead press", "shoulders", r"(?:overhead|shoulder|military|arnold) press(?:es)?|\bohp\b", True),
    Exercise("upright row", "shoulders", r"upright rows?"),
    Exercise("lateral raise", "shoulders", r"(?:lateral|side) raises?"),
    Exercise("front raise", "shoulders", r"front raises?"),
    # Neither.
    Exercise("sit-up", "other", r"sit[- ]?ups?|crunch(?:es)?", bodyweight=True),
    Exercise("leg raise", "other", r"(?:hanging )?(?:leg|knee) raises?", bodyweight=True),
]

# The same exercises as a Turkish speaker says them, in the plain letters `plain` leaves.
_PRES = r"(?:pres\w*|itis\w*|itme\w*|makine\w*)"
_TURKISH = {
    "incline press": rf"(?:egik|egimli) (?:\w+ ){{0,2}}{_PRES}|ust gogus\w*",
    "overhead press": rf"omuz {_PRES}",
    "dumbbell press": rf"dambil\w* (?:gogus |bench )?{_PRES}",
    "chest press": rf"gogus {_PRES}",
    "dip": r"paralel(?: bar\w*)?",
    "push-up": r"sinav",
    "chest fly": r"gogus (?:acis|acma)\w*|kelebek",
    "lateral raise": r"yan(?:a|dan)? (?:omuz )?(?:acis|acma|kaldiris|kaldirma)\w*|yan omuz",
    "front raise": r"one (?:acis|acma|kaldiris|kaldirma)\w*|on omuz",
    "triceps pushdown": r"arka kol(?: (?:itis|itme|cekis|cekme)\w*)?",
    "deadlift": r"(?:yerden|olu) kaldir\w*",
    "chin-up": r"ters (?:tutus )?barfiks",
    "pull-up": r"barfiks",
    "barbell row": r"(?:barla|egilerek) (?:sirt |kurek )?(?:cekis|cekme|row)\w*",
    "lat pulldown": r"(?:lat|kanat) (?:cekis|cekme|makine)\w*|yukaridan (?:cekis|cekme)\w*",
    "seated row": r"(?:oturarak |alttan )?(?:sirt|kurek) (?:cekis|cekme|makine)\w*|oturarak (?:cekis|cekme|row)\w*",
    "dumbbell row": r"(?:dambil\w*|tek kol) (?:sirt |kurek )?(?:cekis|cekme|row)\w*",
    "shrug": r"omuz silk\w*|trapez",
    "rear delt fly": r"arka omuz|ters (?:kelebek|acis)\w*",
    "barbell curl": r"barla (?:on kol|pazu|curl)\w*",
    "curl": r"on kol|pazu\w*",
    "hammer curl": r"cekic(?: curl)?",
    "wrist curl": r"bilek (?:curl|buk\w*)",
    "squat": r"comelme\w*|comelis\w*",
    "leg press": rf"bacak {_PRES}",
    "hip thrust": r"kalca (?:itis|itme|kaldir|kopru)\w*",
    "lunge": r"hamle",
    "back extension": r"bel (?:acis|acma|makine)\w*|ters mekik",
    "leg extension": r"(?:on )?bacak (?:acis|acma|uzat)\w*|on bacak",
    "leg curl": r"(?:arka )?bacak (?:buk|cek)\w*|arka bacak",
    "hip abduction": r"kalca ac\w*|(?:ic|dis) bacak",
    "calf raise": r"(?:kalf|baldir) (?:kaldir\w*|pres\w*|makine\w*)|kalf|baldir",
    "sit-up": r"mekik",
    "leg raise": r"bacak kaldir\w*",
}
_BY_NAME = {e.name: e for e in _CATALOGUE}
_TURKISH_COMPILED = [(re.compile(rf"\b(?:{pattern})\b"), _BY_NAME[name]) for name, pattern in _TURKISH.items()]
_COMPILED = [(re.compile(e.pattern, re.I), e) for e in _CATALOGUE] + _TURKISH_COMPILED
_RANK = {e.name: rank for rank, e in enumerate(_CATALOGUE)}
_PLAIN = str.maketrans("ıİşŞğĞçÇöÖüÜâÂîÎ", "iissggccoouuaaii")


def plain(text: str) -> str:
    """Small letters without Turkish marks, letter for letter: 'Göğüs' -> 'gogus'."""
    return text.translate(_PLAIN).lower()


def exercise_name(said: str) -> str:
    """The name an exercise is kept under. Turkish ones get the English name, so that 'barfiks' and
    'pull-up' are one lift; the dashboard shows it in Turkish again."""
    name = lift_name(said)
    text = plain(name)
    found = [(m.end() - m.start(), exercise.name) for pattern, exercise in _TURKISH_COMPILED for m in pattern.finditer(text)]
    if not found:
        return name
    best = max(found, key=lambda f: f[0])[1]
    helped = re.search(r"\b(?:yardimli|destekli|assisted)\b", text)
    return f"assisted {best}" if helped else best

# How a note about training starts, whoever wrote it: it belongs with the lifts, not on the weight chart.
TRAINING_NOTE = re.compile(r"^\s*(?:training|gym|workout|lifting)\s+(?:note|plan|focus)s?\s*[:.,-]*\s*", re.I)
PLAN = re.compile(r"\bplan(?:s|ned)?\b", re.I)


@lru_cache(maxsize=1024)  # the same few dozen names, asked about again for every set
def classify(name: str) -> Exercise | None:
    """The exercise a logged name is about: the longest match, so 'leg curl' isn't a curl."""
    best, width, text = None, 0, plain(name)
    for pattern, exercise in _COMPILED:
        for match in pattern.finditer(text):
            if match.end() - match.start() > width:
                best, width = exercise, match.end() - match.start()
    return best


def mentioned(text: str) -> list[Exercise]:
    """The exercises free text names, in its order, each once."""
    text = plain(text)
    spans = [(match.start(), match.end(), exercise) for pattern, exercise in _COMPILED for match in pattern.finditer(text)]
    taken: list[tuple[int, int, Exercise]] = []
    for start, end, exercise in sorted(spans, key=lambda s: (s[0] - s[1], s[0])):
        if all(end <= a or start >= b for a, b, _ in taken):
            taken.append((start, end, exercise))
    return list(dict.fromkeys(e for _, _, e in sorted(taken, key=lambda s: s[0]) if not e.generic))


# The days a gym session says it was, then the other names people give one.
# In the plain letters of `plain`, English and Turkish.
_DAY_WORDS = [
    ("push", "Push", r"\bpush\b|\bitis\b"), ("pull", "Pull", r"\bpull\b|\bcekis\b"), ("legs", "Legs", r"\blegs?\b|\bbacak\b"),
    ("shoulders", "Delts", r"\bshoulders?\b|\bdelts?\b|\bomuz\b"),
]
_OTHER_GYM = [
    ("Full", r"\bfull[- ]body\b|\btum vucut\b"), ("Upper", r"\bupper\b|\bust vucut\b"), ("Lower", r"\blower\b|\balt vucut\b"),
    ("Arms", r"\barms?\b|\bbiceps?\b|\btriceps?\b|\bkol\b"), ("Back", r"\bback\b|\bsirt\b"), ("Chest", r"\bchest\b|\bgogus\b"),
    ("Core", r"\bcore\b|\babs\b|\bkarin\b"),
]
_CARDIO = [
    ("Walk", r"walk|yuru"), ("Run", r"\brun|jog|\bkos"), ("Bike", r"bike|cycl|spin|bisiklet"), ("Swim", r"swim|\byuz(?:me|du)"),
    ("Soccer", r"soccer|football|futbol|hali saha"), ("Hike", r"hik(?:e|ing)|doga yuru"), ("Yoga", r"yoga|stretch|esneme"),
    ("Tennis", r"tennis|\btenis"), ("Bowling", r"bowling"), ("Skate", r"skat|paten"),
]
_GYM_OPENING = re.compile(
    r"^\s*(?:spor salonu\w*|salon|agirlik(?: calisma\w*| antrenman\w*)?|fitness|antrenman|spor)\s*(?:[:,;-]\s*|$|(?=itis|cekis|bacak|gogus|sirt|omuz|kol\b|karin))"
)
_DAY_OPENING = re.compile(r"^\s*(?:(?:push|pull|legs?|shoulders?)[- ]day\b|(?:itis|cekis|bacak)\b|omuz gunu)")


def gym_summary(said: str) -> str:
    """A gym session starts with 'Gym', which is how it is told from a walk: 'Salon: itiş' -> 'Gym: itiş'."""
    text = said.strip()
    if opening := _GYM_OPENING.match(plain(text)):
        rest = text[opening.end():].strip()
        return f"Gym: {rest}" if rest else "Gym"
    return f"Gym: {text}" if _DAY_OPENING.match(plain(text)) else text


def gym_parts(summary: str) -> list[str]:
    """The gym sessions in a workout's summary ('Gym: arms, 1 h; Walk, 30 min' has one)."""
    return [part.strip() for part in summary.split(";") if part.strip().lower().startswith("gym")]


@lru_cache(maxsize=1024)
def without_exercises(text: str, only: frozenset[str] | None = None) -> str:
    """Plain text with the exercises it names taken out, or `only` some of them."""
    text = plain(text)
    for pattern, exercise in _COMPILED:
        if only is None or exercise.name in only:
            text = pattern.sub(" ", text)
    return text


def days_named(part: str) -> set[str]:
    """The days a session says it was. 'Gym: leg press, squat' names exercises, not a day."""
    text = without_exercises(part)
    return {day for day, _, pattern in _DAY_WORDS if re.search(pattern, text)}


def other_names(part: str) -> list[str]:
    """The other names it goes by: 'Gym: arms, 1 h' -> ['Arms']."""
    return [label for label, pattern in _OTHER_GYM if re.search(pattern, plain(part))]


def _gym_labels(part: str, details: str, sets: list[dict[str, Any]]) -> list[str]:
    days = days_named(part)
    if not days:
        days = set(trained(sets))
        if days & {"arms", "chest", "back"}:
            return [day.capitalize() for day in ("chest", "back", "arms") if day in days] + [label for day, label, _ in _DAY_WORDS if day in days]
    if not days:
        if other := other_names(part):
            return other if set(other) <= {"Arms", "Back", "Chest"} else other[:1]
        votes = Counter()
        for exercise in [e for e in mentioned(f"{part}. {details}") if e.day != "other"]:
            votes[exercise.day] += 2 if exercise.compound else 1
        days = {day for day, _ in votes.most_common(1)}
    return [label for day, label, _ in _DAY_WORDS if day in days] or ["Gym"]


def trained(sets: list[dict[str, Any]]) -> list[str]:
    """What a day's sets made of it, the main part first: ['legs', 'shoulders']. A curl at the end of push day
    doesn't make it a pull day, so a part counts with a compound lift in it. Shoulders also count with three
    sets of anything, a day of curls and pushdowns is 'arms', and bench and rows without any are 'chest' and 'back'."""
    found: dict[str, Exercise] = {}
    small = 0
    for row in sets:
        exercise = classify(row["exercise"])
        if exercise and exercise.day != "other" and (done := working(row)):
            found[exercise.name] = exercise
            small += done if exercise.day == "shoulders" else 0
    if not found:
        return []
    if {exercise.muscle for exercise in found.values()} <= {"biceps", "triceps"}:
        return ["arms"]
    votes: Counter[str] = Counter()
    for exercise in found.values():
        votes[exercise.day] += 2 if exercise.compound else 1
    whole = {exercise.day for exercise in found.values() if exercise.compound} | ({"shoulders"} if small >= 3 else set())
    main = votes.most_common(1)[0][0]
    days = [day for day, _ in votes.most_common() if day in whole or day == main]
    muscles = {exercise.muscle for exercise in found.values()}
    if {"push", "pull"} <= set(days) and not muscles & {"biceps", "triceps"}:
        days = [{"push": "chest", "pull": "back"}.get(day, day) for day in days]
    return days


def _cardio_label(part: str) -> str:
    found = [(m.start(), label) for label, pattern in _CARDIO if (m := re.search(pattern, plain(part)))]
    return min(found)[1] if found else "Other"


def training_week(
    workouts: list[dict[str, Any]], sets: list[dict[str, Any]], last: dict[str, str], today: date, goal: int
) -> dict[str, Any]:
    """This week and last week, day by day, and which of push, pull and legs is next: the one
    trained longest ago, so that a missed day moves the order along instead of breaking it.
    Shoulders have no turn of their own: they go with any of the three."""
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


# --- one row, several sets -----------------------------------------------------------------

WARM_UP, DROP = "warm-up", "drop"
KINDS = ("work", WARM_UP, DROP)


def each(row: dict[str, Any]) -> list[dict[str, Any]]:
    """Every set of a row: {"lb", "reps", "kind"}, where the kind is None for a working set."""
    if row.get("set_list"):
        return [{"lb": s["lb"], "reps": int(s["reps"]), "kind": s.get("kind")} for s in json.loads(row["set_list"])]
    return [{"lb": row["weight_lb"], "reps": int(row["reps"]), "kind": None} for _ in range(int(row["sets"]))]


def counted(row: dict[str, Any]) -> list[dict[str, Any]]:
    """The sets that count towards a best: all but the warm-ups."""
    return [s for s in each(row) if s["kind"] != WARM_UP]


def working(row: dict[str, Any]) -> int:
    return len(counted(row)) if row.get("set_list") else int(row["sets"])


def best_set(name: str, sets: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The strongest of some sets, the later one of two that are equal."""
    return max(enumerate(sets), key=lambda pair: (strength(name, pair[1]["lb"], pair[1]["reps"]), pair[0]))[1] if sets else None


def as_row(name: str, sets: list[dict[str, Any]]) -> dict[str, Any]:
    """The columns these sets are kept in. Straight sets, all the same, need no list."""
    work = [s for s in sets if s["kind"] != WARM_UP]
    top = best_set(name, work or sets)
    same = all(s["kind"] is None and s["lb"] == top["lb"] and s["reps"] == top["reps"] for s in sets)
    return {
        "sets": sum(1 for s in work if s["kind"] is None) or len(work), "reps": top["reps"], "weight_lb": top["lb"],
        "set_list": None if same else json.dumps([{k: v for k, v in s.items() if v is not None} for s in sets]),
    }


def runs(row: dict[str, Any]) -> list[dict[str, Any]]:
    """The sets with equal ones in a row put together: {"n", "lb", "reps", "kind"}."""
    out: list[dict[str, Any]] = []
    for s in each(row):
        if out and all(out[-1][key] == s[key] for key in ("lb", "reps", "kind")):
            out[-1]["n"] += 1
        else:
            out.append({"n": 1, **s})
    return out


def row_line(row: dict[str, Any], unit: str = "lb") -> str:
    """One row as it is said and written: 'bench press, warm-up 1 x 10 at 95 lb, 3 x 8 at 135 lb, drop set 1 x 12 at 95 lb'."""
    name = row["exercise"]
    if not row.get("set_list"):
        return set_line(name, int(row["sets"]), int(row["reps"]), row["weight_lb"], unit)
    parts, kind = [], None
    for run in runs(row):
        text = set_line("", run["n"], run["reps"], run["lb"], unit, name).strip()
        if run["kind"] != kind:
            text = {WARM_UP: "warm-up ", DROP: "drop set ", None: ""}[run["kind"]] + text
            kind = run["kind"]
        parts.append(text)
    return f"{name}{',' if row['set_list'] and parts[0][0].isalpha() else ''} " + ", ".join(parts)


def is_assisted(name: str) -> bool:
    return "assisted" in name.lower() and "unassisted" not in name.lower()


def set_max(name: str, weight: float, reps: int) -> float | None:
    """The one-rep max a set suggests. None without a real load: bodyweight, or a machine that helps."""
    return None if is_assisted(name) or weight <= 0 else estimated_max(weight, reps)


def strength(name: str, weight: float, reps: int) -> tuple[float, float]:
    """Sorts sets of one lift: heavier and more is better, and less help is better."""
    return (-weight, reps) if is_assisted(name) else (estimated_max(weight, reps) if weight > 0 else 0, reps)


def describe_set(name: str, weight: float, reps: int, unit: str = "lb") -> str:
    if is_assisted(name):
        return f"{reps} reps with {load_text(weight, unit)} of help"
    return f"{load_text(weight, unit)} x {reps}" if weight > 0 else f"{reps} reps at bodyweight"


def set_line(name: str, sets: int, reps: int, weight: float, unit: str = "lb", exercise: str | None = None) -> str:
    """One logged set, as it stands in the workout's details: 'bench press 3 x 8 at 135 lb'."""
    if is_assisted(exercise or name):
        return f"{name} {sets} x {reps} with {load_text(weight, unit)} of help"
    return f"{name} {sets} x {reps} at " + (load_text(weight, unit) if weight > 0 else "bodyweight")


def sorted_under(names: list[str]) -> str:
    """Where the dashboard puts these: 'Under push.', 'Under push (bench press) and legs (squat).'"""
    groups: dict[str, list[str]] = {}
    for name in dict.fromkeys(names):
        exercise = classify(name)
        groups.setdefault(exercise.day if exercise else "other", []).append(name)
    if not groups:
        return ""
    if len(groups) == 1:
        return f"Under {next(iter(groups))}."
    return "Under " + " and ".join(f"{day} ({', '.join(groups[day])})" for day in DAYS if day in groups) + "."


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
    unit: str = "lb",
    planned: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Every lift by part of the body, biggest first: the logged ones, the ones a workout only names, and the
    ones a goal or a training plan names that have no sets yet. `planned`: the ones with a weight for next time."""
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
        done = [{"date": row["date"], **s} for row in sorted(rows, key=lambda row: row["date"]) for s in counted(row)]
        if not done:
            add(name, status="warmed up", last_date=max(row["date"] for row in rows), estimated_max=None)
            continue
        top = best_set(name, done)
        dates = sorted({s["date"] for s in done})
        value = set_max(name, top["lb"], top["reps"])
        change = None
        if len(dates) > 1 and value is not None:
            # Best set against best set: the order within a session says nothing.
            first, last = (best_set(name, [s for s in done if s["date"] == d]) for d in (dates[0], dates[-1]))
            maxes = [set_max(name, s["lb"], s["reps"]) for s in (first, last)]
            if None not in maxes:
                change = round(maxes[1] - maxes[0], 1)
        # The best set of each day, and the days it was better than ever before.
        history, best_dates, record = [], [], None
        for day in dates:
            best = best_set(name, [s for s in done if s["date"] == day])
            value_then = set_max(name, best["lb"], best["reps"])
            history.append({"date": day, "lb": best["lb"], "reps": best["reps"], "max": round(value_then, 1) if value_then is not None else None})
            power = strength(name, best["lb"], best["reps"])
            if record is not None and power > record:
                best_dates.append(day)
            record = power if record is None else max(record, power)
        latest = [run for row in rows if row["date"] == dates[-1] for run in runs(row) if run["kind"] != WARM_UP]
        add(
            name, status="logged", best_weight=top["lb"], best_reps=top["reps"], best_date=top["date"],
            history=history, best_dates=best_dates, last_sets=latest,
            last_date=dates[-1], estimated_max=round(value, 1) if value is not None else None,
            best_text=describe_set(name, top["lb"], top["reps"], unit), assisted=is_assisted(name),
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
    for name in planned:
        if all(lift["name"] != name for lift in lifts):
            add(name, status="planned", estimated_max=None)
    for note in notes:
        if plan := PLAN.search(note["text"]):
            for exercise in mentioned(note["text"][plan.end():]):
                if exercise.name not in covered:
                    add(exercise.name, status="planned", estimated_max=None)

    # When each day was last trained: a curl at the end of push day doesn't make it a pull day.
    last: dict[str, str] = {}
    for lift in lifts:
        exercise = classify(lift["name"])
        if lift.get("last_date") and exercise and (exercise.compound or exercise.day == "shoulders"):
            last[lift["day"]] = max(last.get(lift["day"], ""), lift["last_date"])
    for workout in gym:
        for part in gym_parts(workout["summary"]):
            for day in days_named(part):
                last[day] = max(last.get(day, ""), workout["date"])
    return {"lifts": sorted(lifts, key=order), "last": last, "notes": notes}
