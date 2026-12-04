"""The numbers behind the answers: day totals, the weight trend, the weekly review, what
maintenance really is, where the calories go, and what still fits today.

Everything here is a plain function of rows, so it runs the same in the Worker, on the
laptop and in the tests.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Iterable

from .clock import DEFAULT_ZONE, week_start

KCAL_PER_KG = 7700
LB_PER_KG = 2.20462
FAR_UNDER = 400  # a day this far under target is flagged, not praised
LATEST_END = 9  # a day can end at 9 am at the latest
DEFAULT_FRIEND_FORMAT = "Today's totals: calories = X, protein = X g, fat = X g, carbs = X g, fiber = X g."

# Parts of the log a person can do without. Food and weight are always there.
EXTRAS = ("gym", "sleep", "friend")

Row = dict[str, Any]


# --- targets -----------------------------------------------------------------


@dataclass
class Targets:
    kcal: int = 2000
    protein_low: float | None = None
    protein_high: float | None = None
    goal_kg: float | None = None
    maintenance_low: float | None = None
    maintenance_high: float | None = None
    gym_days: int = 3  # a week
    zone: str = DEFAULT_ZONE
    day_ends: int = 0  # the hour a day ends: 5 for 5 am, 0 for midnight
    height_cm: float | None = None
    friend_format: str = DEFAULT_FRIEND_FORMAT
    limits: list[dict] = field(default_factory=list)
    chosen: bool = False  # there is a daily target; without one, only totals are said and shown
    unit: str = "lb"  # what weights are said and shown in, on the scale and in the gym; they are stored in lb
    language: str | None = None  # what the owner speaks, when it isn't English: "tr"
    extras: list[str] = field(default_factory=lambda: list(EXTRAS))
    phases: list[dict] = field(default_factory=list)  # in order: see phases.py
    milestone: dict | None = None
    history: list[dict] = field(default_factory=list)  # every daily target there was: {"from": day, "kcal": number}

    def phase(self, day: date) -> dict | None:
        """The phase a day is in: the last one that had begun."""
        begun = [phase for phase in self.phases if phase.get("started") and phase["started"] <= day.isoformat()]
        return begun[-1] if begun else None

    def kcal_on(self, day: date) -> int:
        """The target a day had, which a later change doesn't touch."""
        then = [target["kcal"] for target in self.history if target["from"] <= day.isoformat()]
        return then[-1] if then else self.kcal

    def changed(self, kcal: int, day: date, instead_of: str | None = None) -> list[dict]:
        """The history with a new target from a day on. `instead_of`: a day a change is taken back from."""
        targets = [dict(t) for t in self.history] or ([{"from": "", "kcal": self.kcal}] if self.chosen else [])
        targets = [t for t in targets if t["from"] < day.isoformat() and (not t["from"] or t["from"] != instead_of)]
        if not targets or targets[-1]["kcal"] != kcal:
            targets.append({"from": day.isoformat() if targets else "", "kcal": kcal})
        return targets

    def weight(self, lb: float) -> str:
        return f"{lb / LB_PER_KG:.1f} kg" if self.unit == "kg" else f"{lb:.1f} lb"

    def weight_number(self, lb: float) -> str:
        return self.weight(lb).split()[0]

    def load(self, lb: float) -> str:
        return load_text(lb, self.unit)

    def whole(self, lb: float) -> str:
        """An estimate, which a decimal would make look exact."""
        return f"{lb / LB_PER_KG if self.unit == 'kg' else lb:.0f}"


def pounds(weight: float, unit: str) -> float:
    return weight * LB_PER_KG if unit.lower().startswith("k") else weight


def load_text(lb: float, unit: str = "lb") -> str:
    """What was on the bar: '135 lb', '62.5 kg'."""
    return f"{round(lb / LB_PER_KG, 2):g} kg" if unit == "kg" else f"{round(lb, 1):g} lb"


def _range(text: str | None) -> tuple[float | None, float | None]:
    if not text:
        return None, None
    parts = [p for p in str(text).replace("to", "-").split("-") if p.strip()]
    try:
        numbers = [float(p.strip().replace(",", "")) for p in parts]
    except ValueError:
        return None, None
    if not numbers:
        return None, None
    return numbers[0], numbers[-1]


def targets_from(settings: dict[str, str]) -> Targets:
    targets = Targets()
    if settings.get("target_kcal"):
        targets.kcal = int(float(settings["target_kcal"]))
        targets.chosen = True
    targets.protein_low, targets.protein_high = _range(settings.get("protein_target_g"))
    targets.maintenance_low, targets.maintenance_high = _range(settings.get("maintenance_kcal"))
    if settings.get("goal_kg"):
        targets.goal_kg = _range(settings["goal_kg"])[0]
    if settings.get("gym_days"):
        targets.gym_days = int(float(settings["gym_days"]))
    targets.zone = settings.get("timezone") or DEFAULT_ZONE
    targets.day_ends = _range(settings.get("day_ends"))[0] or 0
    targets.day_ends = int(min(LATEST_END, max(0, targets.day_ends)))
    targets.height_cm = _range(settings.get("height_cm"))[0]
    targets.friend_format = settings.get("friend_message_format") or DEFAULT_FRIEND_FORMAT
    targets.unit = "kg" if settings.get("unit") == "kg" else "lb"
    targets.language = settings.get("language") or None
    if settings.get("extras"):  # "gym,sleep", or "none"
        wanted = {part.strip() for part in settings["extras"].split(",")}
        targets.extras = [extra for extra in EXTRAS if extra in wanted]
    def read(key: str, empty: Any) -> Any:
        try:
            return json.loads(settings.get(key) or "null") or empty
        except ValueError:
            return empty

    targets.limits, targets.phases, targets.milestone = read("weekly_limits", []), read("phases", []), read("milestone", None)
    targets.history = read("target_history", [])
    return targets


# --- days --------------------------------------------------------------------


@dataclass
class DayTotal:
    date: date
    kcal: int = 0
    likely_low: int = 0
    likely_high: int = 0
    protein_g: float | None = None
    fat_g: float | None = None
    carbs_g: float | None = None
    fibre_g: float | None = None
    entries: int = 0

    @property
    def likely_mid(self) -> float:
        return (self.likely_low + self.likely_high) / 2


MACROS = ("protein_g", "fat_g", "carbs_g", "fibre_g")


def _day(value: Any) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])


def day_totals(entries: Iterable[Row], day_rows: Iterable[Row] = ()) -> dict[date, DayTotal]:
    """Totals per day. A day from an import may carry a rounding adjustment, a likely range
    and day-level macros; a day logged by voice is the sum of its entries."""
    totals: dict[date, DayTotal] = {}
    stated = {_day(row["date"]): row for row in day_rows}
    known: dict[date, set[str]] = {}
    for entry in entries:
        if entry.get("deleted_at"):
            continue
        when = _day(entry["date"])
        total = totals.setdefault(when, DayTotal(when))
        kcal = int(entry["kcal"])
        total.kcal += kcal
        total.likely_low += int(entry["kcal_likely_low"]) if entry.get("kcal_likely_low") is not None else kcal
        total.likely_high += int(entry["kcal_likely_high"]) if entry.get("kcal_likely_high") is not None else kcal
        total.entries += 1
        for macro in MACROS:
            if entry.get(macro) is not None:
                setattr(total, macro, (getattr(total, macro) or 0) + float(entry[macro]))
                known.setdefault(when, set()).add(macro)
    for when, row in stated.items():
        total = totals.setdefault(when, DayTotal(when))
        total.kcal += int(row.get("kcal_adjust") or 0)
        if row.get("kcal_likely_low") is not None:
            total.likely_low = int(row["kcal_likely_low"])
            total.likely_high = int(row["kcal_likely_high"] or row["kcal_likely_low"])
        for macro in MACROS:
            if row.get(macro) is not None:
                setattr(total, macro, (getattr(total, macro) or 0) + float(row[macro]))
    return totals


def behind_on_protein(day: dict[str, Any], targets: Targets) -> bool:
    """Most of the calories are used, and at this pace the day ends short of protein."""
    target = targets.kcal_on(_day(day["date"]))
    if not targets.chosen or not targets.protein_low or not day.get("kcal") or target <= 0:
        return False
    used = day["kcal"] / target
    return used >= 0.75 and (day.get("protein_g") or 0) / min(used, 1.0) < targets.protein_low


# --- weight ------------------------------------------------------------------


def morning_weights(weigh_ins: Iterable[Row]) -> list[tuple[date, float]]:
    """The first morning weigh-in of each day, in date order."""
    seen: dict[date, float] = {}
    for row in sorted(weigh_ins, key=lambda r: (str(r["date"]), r.get("id") or 0)):
        if row.get("deleted_at") or row.get("kind") != "morning":
            continue
        seen.setdefault(_day(row["date"]), float(row["lb"]))
    return sorted(seen.items())


def rolling_average(points: list[tuple[date, float]], days: int = 7) -> list[tuple[date, float]]:
    out = []
    for when, _ in points:
        window = [lb for d, lb in points if when - timedelta(days=days - 1) <= d <= when]
        out.append((when, sum(window) / len(window)))
    return out


def ema_trend(points: list[tuple[date, float]], alpha: float = 0.1) -> list[tuple[date, float]]:
    """The smoothed trend a single weigh-in can barely move (each day counts for 10%)."""
    if not points:
        return []
    by_day = dict(points)
    trend = points[0][1]
    out = []
    day = points[0][0]
    while day <= points[-1][0]:
        if day in by_day:
            trend += alpha * (by_day[day] - trend)
            out.append((day, trend))
        day += timedelta(days=1)
    return out


def slope_lb_per_week(points: list[tuple[date, float]], end: date, window_days: int = 21) -> float | None:
    """Least-squares change per week over the window; needs 5 weigh-ins spread over a week."""
    inside = [(d, lb) for d, lb in points if end - timedelta(days=window_days - 1) <= d <= end]
    if len(inside) < 5 or (inside[-1][0] - inside[0][0]).days < 7:
        return None
    xs = [(d - inside[0][0]).days for d, _ in inside]
    ys = [lb for _, lb in inside]
    mean_x, mean_y = sum(xs) / len(xs), sum(ys) / len(ys)
    spread = sum((x - mean_x) ** 2 for x in xs)
    if spread == 0:
        return None
    per_day = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys)) / spread
    return per_day * 7


def average_between(points: list[tuple[date, float]], start: date, end: date) -> tuple[float | None, int]:
    inside = [lb for d, lb in points if start <= d <= end]
    return (sum(inside) / len(inside) if inside else None), len(inside)


# --- maintenance ---------------------------------------------------------------


FIRST_WEEK = 7  # days: at the start of a cut the scale drops by water, not by what was eaten
SETTLED = 28  # days of data before the estimate is said as one number


@dataclass
class Maintenance:
    ready: bool
    reason: str = ""
    logged: float | None = None  # from the logged (rounded-up) intake
    likely: float | None = None  # from the likely intake
    low: int | None = None  # the likely one with what the scale's ups and downs leave open, to the nearest 50
    high: int | None = None
    settled: bool = False  # four weeks of data: until then, it is said as a range
    days: int = 0  # with food logged, after the first week
    weigh_ins: int = 0
    since: str | None = None
    slope_lb_week: float | None = None


def _line(points: list[tuple[date, float]]) -> tuple[float, float] | None:
    """The change per day through some weigh-ins, and how unsure that is (its standard error)."""
    if len(points) < 5 or (points[-1][0] - points[0][0]).days < 7:
        return None
    xs = [(d - points[0][0]).days for d, _ in points]
    ys = [lb for _, lb in points]
    mean_x, mean_y = sum(xs) / len(xs), sum(ys) / len(ys)
    spread = sum((x - mean_x) ** 2 for x in xs)
    slope = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys)) / spread
    off = sum((y - mean_y - slope * (x - mean_x)) ** 2 for x, y in zip(xs, ys))
    return slope, math.sqrt(off / (len(xs) - 2) / spread)


def maintenance(
    totals: dict[date, DayTotal],
    points: list[tuple[date, float]],
    end: date,
    start: date | None = None,
    window_days: int = SETTLED,
    min_days: int = 7,
) -> Maintenance:
    """What the body actually burns: average intake, plus whatever the weight trend says the intake was short
    by (1 kg of change is about 7,700 kcal). Morning weigh-ins only (`points`), and without the first week after
    `start`, the day the cut began or else the first day logged."""
    logged_days = sorted(d for d, t in totals.items() if t.entries and d <= end)
    if not logged_days:
        return Maintenance(False, f"needs {min_days} logged days (has 0)")
    begins = (start or logged_days[0]) + timedelta(days=FIRST_WEEK)
    all_data = [d for d in logged_days if d >= begins]
    since = max(begins, end - timedelta(days=window_days - 1))
    logged = [totals[d] for d in all_data if d >= since]
    # The morning after the last day still weighs what was eaten on it.
    weights = [(d, lb) for d, lb in points if since <= d <= end + timedelta(days=1)]
    line = _line(weights)
    about = {"days": len(all_data), "weigh_ins": len(weights), "since": begins.isoformat()}
    if len(logged) < min_days or line is None:
        need = []
        if len(logged) < min_days:
            need.append(f"{min_days} logged days after the first week (has {len(logged)})")
        if line is None:
            need.append("5 morning weigh-ins after it" if len(weights) < 5 else "a longer weigh-in span")
        return Maintenance(False, "needs " + " and ".join(need), **about)
    slope, unsure = line
    burn = -slope / LB_PER_KG * KCAL_PER_KG
    likely = sum(t.likely_mid for t in logged) / len(logged) + burn
    give = max(100.0, 1.3 * unsure / LB_PER_KG * KCAL_PER_KG)
    return Maintenance(
        True,
        logged=sum(t.kcal for t in logged) / len(logged) + burn,
        likely=likely,
        low=int(round((likely - give) / 50) * 50),
        high=int(round((likely + give) / 50) * 50),
        settled=len(all_data) >= SETTLED and (weights[-1][0] - weights[0][0]).days >= SETTLED - FIRST_WEEK,
        slope_lb_week=slope * 7,
        **about,
    )


def goal_date(trend_lb: float | None, goal_kg: float | None, slope: float | None, from_day: date) -> date | None:
    if trend_lb is None or goal_kg is None or slope is None or slope >= 0:
        return None
    to_lose = trend_lb - goal_kg * LB_PER_KG
    if to_lose <= 0:
        return None
    return from_day + timedelta(weeks=to_lose / -slope)


# --- the verdict on a week -----------------------------------------------------

MORNINGS = 4  # weigh-ins a week needs to be compared
SLOW, WANTED, FAST = 0.5, 1.0, 2.0  # lb lost in a week
LOWEST_TARGET = 1500  # never suggest going under this


@dataclass
class Verdict:
    """What this week's average against last week's means for the target. `kind`:

    'early'    too few weigh-ins in one of the two weeks
    'beginning'  the phase began in this week, or in maintenance in the one before it: there is nothing to compare with yet
    'reached'  the cut has got where it was going
    'water'    the first full week of a cut: what went is mostly water
    'good'     lost 1 to 2 lb; 'fair' 0.5 to 1. No change.
    'slow'     lost under 0.5 lb, for one week. No change yet.
    'trim'     the second slow week in a row: 100 to 200 kcal less. 'low' when that would be too little food.
    'fast'     lost over 2 lb: 100 to 200 kcal more
    'steady', 'drifting down', 'drifting up': the same while holding a weight; `adjust` when it is the second week of it
    """

    kind: str
    lost_lb: float | None = None  # a week, going by the days that were weighed
    before_lb: float | None = None  # the week before that
    mornings: int = 0  # this week's
    mornings_before: int = 0
    target_low: int | None = None  # what the target would become
    target_high: int | None = None
    adjust: bool = False
    so_far: bool = False  # the week isn't over: nothing is changed on half of one
    followed: bool = False  # the target has changed since that week, so what it says has been dealt with


def _week_mean(points: list[tuple[date, float]], start: date) -> tuple[float, float, int]:
    """(average weight, the middle of the days it was weighed on, how many)"""
    inside = [(d, lb) for d, lb in points if start <= d <= start + timedelta(days=6)]
    if not inside:
        return 0.0, 0.0, 0
    return sum(lb for _, lb in inside) / len(inside), sum((d - start).days for d, _ in inside) / len(inside), len(inside)


def _lost(points: list[tuple[date, float]], start: date) -> float | None:
    """What was lost from the week before to this one, per week. The first days of a week are closer to the last
    one than a whole week is, so the averages alone would make half a week look slow."""
    (week, middle, n), (before, middle_before, n_before) = _week_mean(points, start), _week_mean(points, start - timedelta(days=7))
    return round((before - week) * 7 / (7 + middle - middle_before), 1) if min(n, n_before) >= MORNINGS else None


def verdict(points: list[tuple[date, float]], start: date, targets: Targets, complete: bool = True) -> Verdict | None:
    """None when there is no target to judge, or the goal is reached and no phase says what comes next."""
    if not targets.chosen:
        return None
    end, before = start + timedelta(days=6), start - timedelta(days=7)
    (week, _, n), n_before = _week_mean(points, start), _week_mean(points, before)[2]
    phase = targets.phase(end)
    began = date.fromisoformat(phase["started"]) if phase else None
    holding = bool(phase) and phase["kind"] == "maintain"
    if n and not phase and targets.goal_kg and week <= targets.goal_kg * LB_PER_KG:
        return None
    if phase and phase["kind"] == "cut" and phase.get("goal_lb") and n >= MORNINGS and week <= phase["goal_lb"]:
        return Verdict("reached", mornings=n, mornings_before=n_before)
    if began and began > (before if holding else start):
        return Verdict("beginning", mornings=n, mornings_before=n_before)
    lost = _lost(points, start)
    if lost is None:
        return Verdict("early", mornings=n, mornings_before=n_before)
    # The week before only counts as another of the same when it was in the same phase, on the same target.
    same = len({targets.kcal_on(before + timedelta(days=i)) for i in range(14)}) == 1
    in_phase = began is None or began <= (before - timedelta(days=7) if holding else before)
    lost_before = _lost(points, before) if same and in_phase else None
    target = targets.kcal_on(end)
    said = Verdict("good", lost, lost_before, n, n_before, so_far=not complete)

    def change(less: bool) -> None:
        by = (-200, -100) if less else (100, 200)
        said.target_low, said.target_high = (target + step for step in by)
        said.adjust = True
        said.followed = any(later["from"] > end.isoformat() for later in targets.history) or targets.phase(date.max) is not phase

    if holding:
        # A pound either way is the scale. Twice the same way is the food.
        said.kind = "steady" if abs(lost) < WANTED else "drifting down" if lost > 0 else "drifting up"
        if said.kind != "steady" and lost_before is not None and abs(lost_before) >= SLOW and (lost_before > 0) == (lost > 0):
            change(less=lost < 0)
        return said
    if lost > FAST:
        if began and before < began + timedelta(days=FIRST_WEEK):
            said.kind = "water"
        else:
            said.kind = "fast"
            change(less=False)
    elif lost >= WANTED:
        said.kind = "good"
    elif lost >= SLOW:
        said.kind = "fair"
    elif lost_before is not None and lost_before < SLOW:
        said.kind = "trim" if target - 100 >= LOWEST_TARGET else "low"
        if said.kind == "trim":
            change(less=True)
            said.target_low = max(said.target_low, LOWEST_TARGET)
    else:
        said.kind = "slow"
    return said


# --- the week ----------------------------------------------------------------


@dataclass
class Week:
    start: date
    end: date  # last day counted (yesterday, in the current week)
    complete: bool
    logged_days: int = 0
    avg_kcal: float | None = None
    avg_likely: float | None = None
    target: int | None = None  # the days' own: a week of the cut is judged by the cut's
    over_target: list[date] = field(default_factory=list)
    far_under: list[date] = field(default_factory=list)
    protein_days: int = 0
    protein_hit: int = 0
    avg_protein: float | None = None
    avg_fibre: float | None = None
    avg_weight: float | None = None
    weigh_ins: int = 0
    previous_avg_weight: float | None = None
    workouts: list[Row] = field(default_factory=list)
    events: list[Row] = field(default_factory=list)
    slope_lb_week: float | None = None
    goal: date | None = None

    @property
    def change(self) -> float | None:
        if self.avg_weight is None or self.previous_avg_weight is None:
            return None
        return self.avg_weight - self.previous_avg_weight

    verdict: Verdict | None = None


def week_review(
    day_in_week: date,
    today: date,
    totals: dict[date, DayTotal],
    points: list[tuple[date, float]],
    workouts: Iterable[Row],
    events: Iterable[Row],
    targets: Targets,
) -> Week:
    start = week_start(day_in_week)
    last = start + timedelta(days=6)
    complete = last < today
    end = last if complete else today - timedelta(days=1)
    week = Week(start, end, complete)
    days = [totals[d] for d in sorted(totals) if start <= d <= end and totals[d].entries]
    week.logged_days = len(days)
    if days:
        week.avg_kcal = sum(t.kcal for t in days) / len(days)
        week.avg_likely = sum(t.likely_mid for t in days) / len(days)
        if targets.chosen:
            week.target = round(sum(targets.kcal_on(t.date) for t in days) / len(days))
            week.over_target = [t.date for t in days if t.kcal > targets.kcal_on(t.date)]
            week.far_under = [t.date for t in days if t.likely_high < targets.kcal_on(t.date) - FAR_UNDER]
        with_protein = [t for t in days if t.protein_g is not None]
        week.protein_days = len(with_protein)
        if with_protein:
            week.avg_protein = sum(t.protein_g for t in with_protein) / len(with_protein)
            if targets.protein_low is not None:
                week.protein_hit = sum(1 for t in with_protein if t.protein_g >= targets.protein_low)
        with_fibre = [t.fibre_g for t in days if t.fibre_g is not None]
        if with_fibre:
            week.avg_fibre = sum(with_fibre) / len(with_fibre)
    week.avg_weight, week.weigh_ins = average_between(points, start, last)
    week.previous_avg_weight, _ = average_between(points, start - timedelta(days=7), start - timedelta(days=1))
    week.verdict = verdict(points, start, targets, complete)
    week.workouts = [w for w in workouts if start <= _day(w["date"]) <= last and not w.get("deleted_at")]
    week.events = [e for e in events if start <= _day(e["date"]) <= last and not e.get("deleted_at")]
    week.slope_lb_week = slope_lb_per_week(points, min(last, today))
    average = rolling_average(points)
    week.goal = goal_date(average[-1][1] if average else None, targets.goal_kg, week.slope_lb_week, today)
    return week


# --- where the calories go ---------------------------------------------------


def calorie_sources(entries: Iterable[Row], food_names: dict[int, str]) -> list[tuple[str, int, int]]:
    """(name, kcal, days) by food, biggest first. Entries tied to a food are grouped under it."""
    kcal: dict[str, int] = {}
    days: dict[str, set] = {}
    for entry in entries:
        if entry.get("deleted_at"):
            continue
        name = food_names.get(entry.get("food_id")) or entry["name"]
        kcal[name] = kcal.get(name, 0) + int(entry["kcal"])
        days.setdefault(name, set()).add(str(entry["date"]))
    return sorted(((n, kcal[n], len(days[n])) for n in kcal), key=lambda item: -item[1])


# --- rules -------------------------------------------------------------------


def limit_use(limits: list[dict], entries: Iterable[Row]) -> list[tuple[dict, float]]:
    """How much of each weekly limit the given entries used ('max 2 cans of albacore')."""
    out = []
    rows = [e for e in entries if not e.get("deleted_at")]
    for limit in limits:
        word = limit["word"].lower().rstrip("s")
        used = 0.0
        for entry in rows:
            if word in entry["text"].lower():
                used += float(entry["count"]) if entry.get("count") else 1
        out.append((limit, used))
    return out


# --- lifts ---------------------------------------------------------------------

LIFT_ALIASES = {
    "bench": "bench press", "benchpress": "bench press", "flat bench": "bench press",
    "ohp": "overhead press", "shoulder press": "overhead press", "military press": "overhead press",
    "squats": "squat", "back squat": "squat", "deadlifts": "deadlift", "rdl": "romanian deadlift",
    "pull up": "pull-up", "pullups": "pull-up", "pull ups": "pull-up", "lat pull down": "lat pulldown",
    "hip thrusts": "hip thrust", "leg presses": "leg press",
}


def lift_name(text: str) -> str:
    """'Bench' -> 'bench press': one name per lift, so its history lines up."""
    name = " ".join(text.lower().replace("the ", " ").replace(";", ",").split())  # a ; stands between sets in the details
    return LIFT_ALIASES.get(name, name)


def estimated_max(weight: float, reps: int) -> float:
    """Epley's one-rep max estimate: good enough to see progress between sessions."""
    return weight if reps <= 1 else weight * (1 + reps / 30)


# --- what still fits ---------------------------------------------------------


@dataclass
class Suggestion:
    food: Row
    amount_text: str
    kcal: float
    protein_g: float | None


def what_fits(foods: Iterable[Row], kcal_left: float, protein_short: float = 0, skip_words: Iterable[str] = ()) -> list[Suggestion]:
    """Portions of the owner's own foods that fit in what is left: the most protein per
    calorie first when protein is short, the smallest first otherwise."""
    skip = [w.lower().rstrip("s") for w in skip_words]
    out: list[Suggestion] = []
    for food in foods:
        if any(word in food["name"].lower() for word in skip):
            continue
        kcal_high = food.get("kcal_high")
        grams = food.get("amount_grams")
        piece = food.get("piece_kcal_high")

        def protein_for(kcal: float) -> float | None:
            if food.get("protein_g") is None or not kcal_high:
                return None
            return food["protein_g"] * kcal / kcal_high

        if piece:
            # Whole pieces: as many as fit, up to the label's own serving (3 to 5 at most).
            per_serving = min(5, max(1, int(food.get("pieces") or 3)))
            count = min(per_serving, int(kcal_left // piece))
            if count < 1:
                continue
            kcal = count * piece
            unit = "piece" if count == 1 else "pieces"
            out.append(Suggestion(food, f"{count} {unit}", kcal, protein_for(kcal)))
        elif kcal_high and grams:
            per_gram = kcal_high / grams
            serving = grams * 1.5 if grams < 100 else grams
            portion = min(serving, kcal_left / per_gram)
            portion = math.floor(portion / 5) * 5
            if portion < 15:
                continue
            kcal = portion * per_gram
            out.append(Suggestion(food, f"{portion:g} g", kcal, protein_for(kcal)))
    if protein_short > 0:
        with_protein = [s for s in out if s.protein_g]
        with_protein.sort(key=lambda s: -(s.protein_g / max(s.kcal, 1)))
        return with_protein
    out.sort(key=lambda s: s.kcal)
    return out
