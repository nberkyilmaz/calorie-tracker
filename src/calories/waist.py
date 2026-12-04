"""The waist, measured at the navel every two to four weeks: slower than the scale, and not moved by water."""

from __future__ import annotations

from datetime import date, timedelta
from typing import TYPE_CHECKING, Any

from .analytics import LB_PER_KG
from .reply import Reply, short_day

if TYPE_CHECKING:
    from .service import Tracker

CM_PER_INCH = 2.54
SOON, LATE = 14, 28  # days: measured again within two weeks says little, after four it is time
HALF = 0.5  # the waist is best under half the height


def centimetres(value: float, unit: str | None) -> float | None:
    """A waist in cm, or None when it can't be one."""
    cm = round(value * CM_PER_INCH if (unit or "cm").lower().startswith("in") else value, 1)
    return cm if 45 <= cm <= 200 else None


def bmi(lb: float, height_cm: float) -> float:
    return lb / LB_PER_KG / (height_cm / 100) ** 2


def numbers(cm: float | None, average_lb: float | None, height_cm: float | None) -> dict[str, float | None]:
    """The two figures that go together: BMI from the week's average, and the waist against the height."""
    return {
        "bmi": round(bmi(average_lb, height_cm), 1) if average_lb and height_cm else None,
        "ratio": round(cm / height_cm, 3) if cm and height_cm else None,
        "half_height_cm": round(height_cm * HALF, 1) if height_cm else None,
    }


def said(figures: dict[str, float | None]) -> str:
    parts = []
    if figures["ratio"] is not None:
        parts.append(f"Waist to height is {figures['ratio']:.2f}; under 0.5 is {figures['half_height_cm']:g} cm at this height.")
    if figures["bmi"] is not None:
        parts.append(f"BMI {figures['bmi']:g} from the 7-day average.")
    return " ".join(parts)


async def log_waist(t: Tracker, value: float, unit: str | None = None, day: str | None = None, note: str | None = None) -> Reply:
    """One a day: a second one replaces the first."""
    cm = centimetres(value, unit)
    if cm is None:
        return Reply(f"{value:g} {unit or 'cm'} doesn't look like a waist; nothing logged.", error=True)
    when = await t.day(day)
    rows = await t.waists()
    same = [row for row in rows if row["date"] == when.isoformat()]
    if same:
        await t.store.run("UPDATE waist SET cm = ?, note = COALESCE(?, note) WHERE id = ?", (cm, note, same[0]["id"]))
    else:
        await t.store.run("INSERT INTO waist (date, cm, note) VALUES (?, ?, ?)", (when.isoformat(), cm, note))
    text = f"{'Changed to' if same else 'Logged'} a waist of {cm:g} cm."
    earlier = [row for row in rows if row["date"] < when.isoformat()]
    if earlier:
        last, change = earlier[-1], round(cm - earlier[-1]["cm"], 1)
        moved = "the same as" if change == 0 else f"{'down' if change < 0 else 'up'} {abs(change):g} cm from"
        text += f" That is {moved} {short_day(last['date'])}."
        if (when - date.fromisoformat(last["date"])).days < SOON:
            text += " Every two to four weeks is enough: closer together, it is mostly how the tape sat."
    else:
        text += " The first one, so the next says how it moves: in two to four weeks, at the navel, the same way."
    outlook = await t.outlook()
    figures = numbers(cm, outlook["average_lb"], (await t.targets()).height_cm)
    if line := said(figures):
        text += f" {line}"
    return Reply(text + await t.filed(when), {"date": when.isoformat(), "cm": cm, **figures})


async def overview(t: Tracker, average_lb: float | None) -> dict[str, Any]:
    """For the page: every measurement, the two figures, and when the next one makes sense."""
    rows = await t.waists()
    last = rows[-1] if rows else None
    return {
        "points": [[row["date"], row["cm"]] for row in rows],
        **numbers(last["cm"] if last else None, average_lb, (await t.targets()).height_cm),
        "next_from": (date.fromisoformat(last["date"]) + timedelta(days=SOON)).isoformat() if last else None,
        "due": bool(last) and (await t.today() - date.fromisoformat(last["date"])).days >= LATE,
    }
