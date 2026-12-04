"""The standing training plan: one text and one split, changed in place and tied to no date."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from . import rotation
from .reply import Reply, short_day

if TYPE_CHECKING:
    from .service import Tracker


async def training_plan(t: Tracker, plan: str | None = None, split: Any = None, next_day: str | None = None,
                        clear: list[str] | None = None) -> Reply:
    """Reads the plan, or changes the parts that are given."""
    changes: dict[str, str] = {}
    gone = {"plan": ["training_plan"], "split": ["split", "split_next"]}
    dropped = [key for name in (clear or []) for key in gone.get(name, [])]
    if plan is not None and plan.strip():
        changes["training_plan"] = plan.strip()
    days = await t.split()
    if split:
        try:
            days = rotation.read(split)
        except ValueError as error:
            return Reply(f"Nothing changed: {error}.", error=True)
        changes["split"] = json.dumps(days, ensure_ascii=False)
        dropped.append("split_next")
    if next_day:
        current = await t.rotation()
        step = rotation.find(next_day, days, (current["step"] - 1) if current and not split else None)
        if step is None:
            known = ", ".join(days) or "there is no split yet"
            return Reply(f"Nothing changed: {next_day} isn't a day of the split ({known}).", error=True)
        changes["split_next"] = json.dumps({"step": step, "at": t.stamp(), "day": (await t.today()).isoformat()})
    dropped = [key for key in dropped if key not in changes]
    if dropped:
        await t.store.batch([("DELETE FROM settings WHERE key = ?", (key,)) for key in dropped])
        t.forget_settings()
    if changes:
        await t.save_settings(changes)
    text = await plan_text(t)
    settings = await t.settings()
    data = {"plan": settings.get("training_plan"), "split": days if "split" in settings else [], "next": await t.rotation()}
    return Reply(("Changed. " if changes or dropped else "") + (text or "There is no training plan yet. Say the split and the rules, and it is kept."), data)


async def plan_text(t: Tracker) -> str:
    """The split with what is next, then the plan."""
    parts = []
    if current := await t.rotation():
        days = await t.split()
        parts.append(f"The split: {', '.join(f'{i}. {day}' for i, day in enumerate(days, 1))}.")
        last = f", last done on {short_day(current['last'])}" if current["last"] else ", not done yet"
        parts.append(f"Next is {current['name']}, day {current['step']} of {current['of']}{last}.")
    if plan := (await t.settings()).get("training_plan"):
        parts.append(f"The plan: {plan}")
    return " ".join(parts)
