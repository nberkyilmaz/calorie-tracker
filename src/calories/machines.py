"""What an exercise is done on: the machine, what it weighs with nothing on it, and what comes next.

Totals are worked out here from plates per side, so the same machine gives the same number every time.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from datetime import date, datetime
from typing import TYPE_CHECKING, Any

from . import analytics, lifts, once
from .analytics import LB_PER_KG, Targets
from .clock import today
from .reply import Reply

if TYPE_CHECKING:
    from .service import Tracker

Row = dict[str, Any]

BAR_LB, BAR_KG = 45.0, 20.0
# Done with a barbell unless the name says otherwise.
_BARBELL = {
    "bench press", "incline press", "close-grip bench press", "deadlift", "barbell row", "squat", "romanian deadlift", "overhead press",
}
_NOT_A_BARBELL = re.compile(r"\b(?:machine|smith|dumbbells?|db|cables?|guided|hack|goblet|kettlebells?|seated|bands?)\b")
_FILLER = {"machine", "the", "a", "an", "with", "on", "exercise", "and"}
_WITH_DUMBBELLS_ANYWAY = {"lateral raise", "front raise", "hammer curl", "lunge"}
CLEARS = {
    "machine": ("machine", "start_lb", "note"), "start_weight": ("start_lb",), "next": ("next_lb", "next_sets", "next_reps", "next_note"),
    "next_weight": ("next_lb",), "goal": (),
}
FIELDS = ("machine", "start_lb", "note", "next_lb", "next_sets", "next_reps", "next_note")


def _words(name: str) -> tuple[str, ...]:
    said = [word.rstrip("s") for word in re.findall(r"[a-z]+", lifts.plain(name))]
    kind = lifts.classify(name)
    # "Bench press machine" is not the bench press. "Guided bar machine" is the guided bar.
    other = _NOT_A_BARBELL.search(lifts.plain(name).replace("machine", " "))
    filler = _FILLER - {"machine"} if kind and kind.name in _BARBELL and not other else _FILLER
    if kind and kind.name in _WITH_DUMBBELLS_ANYWAY:
        filler = filler | {"dumbbell", "db"}
    words = [word for word in dict.fromkeys(said) if word not in filler]
    return tuple(words if {"low", "high"} <= set(words) else sorted(words))  # low to high is not high to low


def known_name(name: str, known: list[str]) -> str:
    """The name a lift already goes by: 'smith machine overhead press' is 'overhead press, smith machine'.
    Only when the words are the same, so that a barbell and a machine stay two lifts."""
    if name in known:
        return name
    words = _words(name)
    return next((other for other in known if words and _words(other) == words), name)


async def names(t: Tracker) -> list[str]:
    """Every name a lift goes by, the ones with a machine first, then the most used."""
    set_up, sets = await t.store.many([once.EXERCISES, once.SETS])
    used = Counter(row["exercise"] for row in sets)
    return list(dict.fromkeys([*(row["name"] for row in set_up), *sorted(used, key=lambda name: (-used[name], name))]))


def bar(name: str, unit: str) -> float | None:
    """What a barbell weighs, in lb, for the lifts that are done with one."""
    kind = lifts.classify(name)
    if not kind or kind.name not in _BARBELL or _NOT_A_BARBELL.search(lifts.plain(name)):
        return None
    return BAR_KG * LB_PER_KG if unit == "kg" else BAR_LB


def _side(said: Any) -> float:
    return float(sum(float(plate) for plate in said)) if isinstance(said, list) else float(said)


def total(name: str, plates_per_side: Any, unit: str, profile: Row | None) -> tuple[float, str]:
    """(the weight in lb, how it was worked out)."""
    side = _side(plates_per_side)
    start = (profile or {}).get("start_lb")
    text = f"{side:g} a side"
    if start is None:
        # A machine nobody weighed is not a barbell, whatever the lift is usually done with.
        machine = lifts.plain((profile or {}).get("machine") or "")
        start = bar(name, unit) if not machine or re.search(r"\bbar(?:bell)?\b", machine) and not _NOT_A_BARBELL.search(machine) else None
        text += f" and a {BAR_KG if unit == 'kg' else BAR_LB:g} {unit} bar" if start else ", only the plates: what the machine itself weighs isn't saved"
    elif start:
        text += f" and {analytics.load_text(start, unit)} for the {profile.get('machine') or 'machine'} itself"
    else:
        text += ", the machine itself not counted"
    return round(2 * analytics.pounds(side, unit) + (start or 0), 2), text


def sets_from(item: Row, name: str, unit: str, profile: Row | None) -> tuple[list[Row], str]:
    """The sets of one item as they were said, in lb, and how plates were added up."""
    unit, how, out = item.get("unit") or unit, "", []
    for said in item.get("set_list") or [item]:
        if said.get("plates_per_side") is not None:
            lb, how = total(name, said["plates_per_side"], said.get("unit") or unit, profile)
        else:
            lb = round(analytics.pounds(float(said["weight"]), said.get("unit") or unit), 2)
        kind = said.get("kind")
        out += [{"lb": lb, "reps": int(said["reps"]), "kind": None if kind == "work" else kind or None} for _ in range(int(said.get("sets") or 1))]
    return out, how


def is_done(name: str, planned_lb: float, done: list[Row]) -> bool:
    """Whether some sets reach the weight that was planned. On a machine that helps, less is more."""
    if lifts.is_assisted(name):
        return min(s["lb"] for s in done) <= planned_lb + 0.05
    return max(s["lb"] for s in done) >= planned_lb - 0.05


def planned_since(profile: Row, name: str, day_sets: list[Row], when: date, targets: Targets) -> bool:
    """Whether the weight for next time was said during this session, or after the day that is being logged:
    then it is still to come."""
    said = profile.get("updated_at") or ""
    if not said:
        return False
    day = today(targets.zone, datetime.fromisoformat(said.replace("Z", "+00:00")), targets.day_ends)
    return day > when or any(row["exercise"] == name and (row.get("created_at") or "") <= said for row in day_sets)


def next_text(profile: Row | None, targets: Targets) -> str:
    """'205 lb, 3 x 12 (95 a side)'"""
    if not profile:
        return ""
    parts = [targets.load(profile["next_lb"])] if profile.get("next_lb") is not None else []
    if profile.get("next_reps"):
        parts.append(f"{int(profile['next_sets'])} x {int(profile['next_reps'])}" if profile.get("next_sets") else f"{int(profile['next_reps'])} reps")
    if parts and profile.get("next_lb") and profile.get("start_lb") is not None:
        side = (profile["next_lb"] - profile["start_lb"]) / 2
        if side > 0:
            parts[0] += f" ({targets.load(side).split()[0]} a side)"
    if profile.get("next_note"):
        parts.append(profile["next_note"])
    return ", ".join(parts)


def machine_text(profile: Row | None, targets: Targets) -> str:
    """'smith machine, 15 lb empty'"""
    if not profile:
        return ""
    parts = [profile["machine"]] if profile.get("machine") else []
    if profile.get("start_lb"):
        parts.append(f"{targets.load(profile['start_lb'])} empty")
    elif profile.get("start_lb") == 0:
        parts.append("the machine itself isn't counted")
    if profile.get("note"):
        parts.append(profile["note"])
    return ", ".join(parts)


async def setup(t: Tracker, exercise: str, changes: Row) -> Reply:
    """What an exercise is done on and what is planned for next time; without changes, what is saved."""
    targets = await t.targets()
    name = known_name(lifts.exercise_name(exercise), await names(t))
    before = (await t.profiles()).get(name)
    unit = changes.get("unit") or targets.unit
    new = {field: (before or {}).get(field) for field in FIELDS}
    cleared = set(changes.get("clear") or [])
    for word, fields in CLEARS.items():
        if word in cleared:
            new.update(dict.fromkeys(fields))
    for field in ("machine", "note", "next_note"):
        if changes.get(field) is not None:
            new[field] = " ".join(str(changes[field]).split()) or None
    for field in ("next_sets", "next_reps"):
        if changes.get(field) is not None:
            new[field] = int(changes[field]) or None
    if changes.get("start_weight") is not None:
        new["start_lb"] = round(analytics.pounds(float(changes["start_weight"]), unit), 2)
    if changes.get("next_weight") is not None:
        new["next_lb"] = round(analytics.pounds(float(changes["next_weight"]), unit), 2)
    how = ""
    if changes.get("next_plates_per_side") is not None:
        new["next_lb"], how = total(name, changes["next_plates_per_side"], unit, new)
    if any(value is not None and value < 0 for value in (new["start_lb"], new["next_lb"], new["next_sets"], new["next_reps"])):
        return Reply("Nothing saved: a weight, a set or a rep can't be less than 0.", error=True)
    goals = await t.lift_goals()
    goal = goals.get(name)
    if "goal" in cleared:
        goals.pop(name, None)
    if changes.get("goal_weight"):
        goals[name] = round(analytics.pounds(float(changes["goal_weight"]), unit), 1)
    if goals.get(name) != goal:
        await t.save_settings({"lift_goals": json.dumps(goals)})
    differs = new != {field: (before or {}).get(field) for field in FIELDS}
    changed = differs or goals.get(name) != goal
    if differs and any(value is not None for value in new.values()):
        await t.store.run(
            f"INSERT INTO exercises (name, {', '.join(FIELDS)}, updated_at) VALUES (?, {', '.join('?' for _ in FIELDS)}, ?) "
            f"ON CONFLICT (name) DO UPDATE SET {', '.join(f'{f} = excluded.{f}' for f in FIELDS)}, updated_at = excluded.updated_at",
            (name, *(new[field] for field in FIELDS), t.stamp()),
        )
    elif differs:  # the last thing that was saved for it is cleared
        await t.store.run("DELETE FROM exercises WHERE name = ?", (name,))
    said = [f"on the {text}" if new["machine"] else text for text in [machine_text(new, targets)] if text]
    if planned := next_text(new, targets):
        said.append(f"next time {planned}")
    if goals.get(name):
        said.append(f"goal {targets.load(goals[name])}")
    if how and "only the plates" in how:
        said.append("that counts only the plates: say what the machine weighs empty and it is added")
    text = f"{'Saved' if changed else 'Saved already' if changes else 'Saved so far'} for {name}: " + "; ".join(said) + "." if said else f"Nothing is saved for {name}."
    return Reply(text, {"exercise": name, **new, "goal_lb": goals.get(name)})
