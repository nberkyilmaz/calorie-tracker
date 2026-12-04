"""The long plan: a cut to a weight, then holding it, each with a target of its own, and a date it is all for.

Phases are kept in order in the settings, as JSON. One that has begun has a start date, and the last of those
is the current one. The daily target is still the one setting it always was: starting a phase sets it.
"""

from __future__ import annotations

import json
import re
from datetime import date
from typing import TYPE_CHECKING, Any

from .analytics import LB_PER_KG, Targets, pounds
from .reply import Reply, short_day

if TYPE_CHECKING:
    from .service import Tracker

Phase = dict[str, Any]

CUT, MAINTAIN = "cut", "maintain"
LOWEST, HIGHEST = 1000, 6000  # a daily target outside this was misheard
MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


def milestone(said: str, today: date) -> dict[str, str]:
    """'2027-06-12', '2027-06', 'June 2027', 'June' -> the day it is at the earliest, and how to say it."""
    text = said.strip()
    if match := re.fullmatch(r"(\d{4})-(\d{1,2})(?:-(\d{1,2}))?", text):
        year, month, day = int(match[1]), int(match[2]), match[3]
    elif match := re.fullmatch(r"([a-z]{3,9})\.?\s*(\d{1,2})?(?:,?\s*(\d{4}))?", text, re.I):
        month = MONTHS.get(match[1][:3].lower(), 0)
        day, year = match[2], int(match[3]) if match[3] else today.year
        if month and not match[3] and (month, int(day or 28)) < (today.month, today.day):
            year += 1
    else:
        raise ValueError(f"{said} isn't a date; give it as YYYY-MM-DD, or YYYY-MM when only the month is known")
    try:
        when = date(year, month, int(day or 1))
    except ValueError:
        raise ValueError(f"{said} isn't a date; give it as YYYY-MM-DD, or YYYY-MM when only the month is known") from None
    if when < today.replace(day=1):
        raise ValueError(f"{said} is in the past")
    return {"date": when.isoformat(), "said": f"{when:%b} {when.day}, {when.year}" if day else f"{when:%B} {when.year}"}


def phase_text(phase: Phase, targets: Targets) -> str:
    """'a cut to 150 lb on 1,700 kcal a day'"""
    if phase["kind"] == CUT:
        text = f"a cut to {targets.load(phase['goal_lb'])}" if phase.get("goal_lb") else "a cut"
    else:
        text = f"holding {targets.load(phase['goal_lb'])}" if phase.get("goal_lb") else "maintenance"
    if phase.get("kcal"):
        text += f" on {phase['kcal']:,} kcal a day"
    if phase.get("low") and phase.get("high"):
        text += f" ({phase['low']:,} to {phase['high']:,} is fine)"
    return text


def _named(phases: list[Phase], running: Phase | None, kind: str, begins: date | None, today: date) -> tuple[Phase, date | None, str | None]:
    """The phase that is meant, in its place in the list: (the phase, the day its target starts from, the day a target is taken
    back from). One that is planned comes first when something starts, the one they are in when something changes."""
    planned = next((p for p in phases if p["kind"] == kind and not p.get("started")), None)
    same = running if running and running["kind"] == kind else None
    if not begins:
        if phase := same or planned:
            return phase, None, None
        phases.append(_new(phases, kind))
        return phases[-1], None, None
    day = begins.isoformat()
    at = next((i for i, p in enumerate(phases) if p is running), None)
    before = phases[at - 1] if at else None
    if running and running["started"] == day and before and before["kind"] == kind:
        # They take back what they started that day: the phase before goes on, and the other is planned again.
        running["started"] = None
        phases.append(phases.pop(at))
        return before, begins, day
    if same and not planned:
        was = same["started"]
        if date.fromisoformat(was) == begins or begins == today:
            return same, None, None
        same["started"] = day
        phases.remove(same)
        _put(phases, same)
        return same, begins, was
    phase = planned or _new(phases, kind)
    if planned:
        phases.remove(planned)
    phase["started"] = day
    _put(phases, phase)
    return phase, begins, None


def _new(phases: list[Phase], kind: str) -> Phase:
    """A new phase eats what the last one of its kind did, unless something else is said."""
    last = next((p for p in reversed(phases) if p["kind"] == kind), {})
    return {"kind": kind, "goal_lb": None, "kcal": last.get("kcal"), "low": last.get("low"), "high": last.get("high"), "started": None}


def _put(phases: list[Phase], phase: Phase) -> None:
    """In order of their start, the planned ones last, and of two that start on a day the one said last."""
    at = sum(1 for p in phases if p.get("started") and p["started"] <= phase["started"])
    phases.insert(at, phase)


def _set_kcal(phase: Phase, numbers: dict[str, float | None]) -> None:
    """The daily calories and the range around them, kept to each other."""
    was = phase.get("kcal")
    for key, value in numbers.items():
        if value is not None:
            phase[key] = int(value)
    low, high = phase.get("low"), phase.get("high")
    if low and high and low > high:
        phase["low"], phase["high"] = low, high = high, low
    if not (low and high):
        return
    if numbers["kcal"] is None and not (phase.get("kcal") and low <= phase["kcal"] <= high):
        phase["kcal"] = int(round((low + high) / 2, -1))
    elif numbers["kcal"] is not None and numbers["low"] is None and numbers["high"] is None and not low <= phase["kcal"] <= high:
        moved = phase["kcal"] - was if was else 0
        phase["low"], phase["high"] = (low + moved, high + moved) if moved else (None, None)


async def set_phase(t: Tracker, kind: str | None = None, start: str | None = None, goal_weight: float | None = None,
                    unit: str | None = None, kcal: float | None = None, kcal_low: float | None = None, kcal_high: float | None = None,
                    milestone_date: str | None = None, milestone_name: str | None = None, clear: list[str] | None = None) -> Reply:
    """Reads the plan, or changes the phase that is named."""
    targets, today = await t.targets(), await t.today()
    phases = [dict(phase) for phase in targets.phases]
    changes: dict[str, str] = {}
    gone: list[str] = []
    numbers = {"kcal": kcal, "low": kcal_low, "high": kcal_high}
    given = any(value is not None for value in (start, goal_weight, *numbers.values()))
    if given and kind not in (CUT, MAINTAIN):
        return Reply("Nothing changed: say which phase, the cut or maintenance.", error=True)
    for value in numbers.values():
        if value is not None and not LOWEST <= value <= HIGHEST:
            return Reply(f"Nothing changed: {value:,.0f} kcal a day doesn't look right.", error=True)
    if "phases" in (clear or []):
        phases = []
        gone.append("phases")
    if "milestone" in (clear or []):
        gone.append("milestone")
    if given:
        begins = None
        if start:
            try:
                begins = await t.day(start, exact=True)
            except ValueError:
                return Reply(f"Nothing changed: {start} isn't a day; give it as YYYY-MM-DD or 'today'.", error=True)
            if begins > today:
                return Reply("Nothing changed: a phase starts on the day itself, so say so then.", error=True)
        at = next((i for i, phase in enumerate(targets.phases) if phase is targets.phase(today)), None)
        running = phases[at] if at is not None and phases else None
        phase, from_day, instead_of = _named(phases, running, kind, begins, today)
        if goal_weight is not None:
            phase["goal_lb"] = round(pounds(goal_weight, unit or targets.unit), 1)
        _set_kcal(phase, numbers)
        if begins and phase.get("kcal") is None and kind == CUT and targets.chosen and not (running and running["kind"] == MAINTAIN):
            phase["kcal"] = targets.kcal
        if begins and phase.get("kcal") is None:
            return Reply("Nothing changed: say how many calories a day it starts with.", error=True)
        if begins and running is phase and from_day is None and goal_weight is None and not any(numbers.values()):
            return Reply(f"That is the phase they are in, since {short_day(phase['started'])}. To change the day it began, give the date.", error=True)
        changes["phases"] = json.dumps(phases)
        now = [p for p in phases if p.get("started") and p["started"] <= today.isoformat()]
        if now and now[-1] is phase and phase.get("kcal") and (from_day or phase["kcal"] != targets.kcal):
            changes["target_kcal"] = str(phase["kcal"])
            changes["target_history"] = json.dumps(targets.changed(phase["kcal"], from_day or today, instead_of))
    if milestone_date:
        try:
            changes["milestone"] = json.dumps({**milestone(str(milestone_date), today), "name": milestone_name or (targets.milestone or {}).get("name")})
        except ValueError as error:
            return Reply(f"Nothing changed: {error}.", error=True)
    elif milestone_name:
        if not targets.milestone:
            return Reply("Nothing changed: the milestone needs a date.", error=True)
        changes["milestone"] = json.dumps({**targets.milestone, "name": milestone_name})
    gone = [key for key in gone if key not in changes]
    if gone:
        await t.store.batch([("DELETE FROM settings WHERE key = ?", (key,)) for key in gone])
        t.forget_settings()
    if changes:
        await t.save_settings(changes)
    text = await plan_text(t)
    targets = await t.targets()
    return Reply(("Changed. " if changes or gone else "") + (text or "There are no phases yet. Say the goal of the cut, and what comes after it."), {
        "phases": targets.phases, "milestone": targets.milestone, "target": targets.kcal if targets.chosen else None,
    })


async def plan_text(t: Tracker) -> str:
    """Where the owner is in the plan, what comes next, and whether it is on time."""
    targets, today = await t.targets(), await t.today()
    parts = []
    current = targets.phase(today)
    if current:
        parts.append(f"Now {phase_text(current, targets)}, since {short_day(current['started'])}.")
    for phase in targets.phases:
        if not phase.get("started"):
            parts.append(f"{'Then' if current else 'Planned:'} {phase_text(phase, targets)}.")
    if parts or targets.milestone:
        outlook = await t.outlook()
        for goal in outlook["goals"]:
            if goal["date"]:
                parts.append(f"{targets.whole(goal['lb'])} {targets.unit} comes around {long_day(goal['date'], today)} at this rate.")
        if stone := targets.milestone:
            name = f"{stone['name']}, " if stone.get("name") else ""
            parts.append(f"The milestone: {name}{stone['said']}" + (f", {on_time(outlook, stone, today)}." if outlook["goals"] else "."))
    return " ".join(parts)


def long_day(day: str, today: date) -> str:
    when = date.fromisoformat(day)
    return short_day(when) + (f", {when.year}" if when.year != today.year else "")


def weeks_to_spare(outlook: dict[str, Any], stone: dict[str, str]) -> int | None:
    """Between the first goal and the milestone, at the current rate. None without a rate."""
    first = outlook["goals"][0]["date"] if outlook["goals"] else None
    return (date.fromisoformat(stone["date"]) - date.fromisoformat(first)).days // 7 if first else None


def weeks_away(stone: dict[str, str], today: date) -> int:
    return max(0, (date.fromisoformat(stone["date"]) - today).days // 7)


def on_time(outlook: dict[str, Any], stone: dict[str, str], today: date) -> str:
    left, away = weeks_to_spare(outlook, stone), weeks_away(stone, today)
    if left is None:
        return f"{away} weeks away"
    return f"{away} weeks away, with {left} weeks to spare" if left >= 0 else f"{away} weeks away, and {-left} weeks too soon at this rate"


def goals_of(targets: Targets, today: date) -> list[float]:
    """The weights to reach, the nearest first: the cut's goal, then the goal weight."""
    current = targets.phase(today)
    wanted = [phase["goal_lb"] for phase in targets.phases if phase["kind"] == CUT and phase.get("goal_lb") and (not phase.get("started") or phase == current)]
    if targets.goal_kg:
        wanted.append(round(targets.goal_kg * LB_PER_KG, 1))
    out: list[float] = []
    for lb in sorted(wanted, reverse=True):
        if all(abs(lb - other) > 1 for other in out):
            out.append(lb)
    return out
