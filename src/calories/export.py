"""The whole log as Markdown, in the shape the chat used to export it.

It is a backup a person can read, something to paste into a chat or send to a friend, and
the importer reads it back: export, import, export again gives the same totals.
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from . import analytics
from .parse import EXERCISE
from .service import Tracker, food_from_row
from .sleep import hours_text, night_text

NO_FOOD = analytics.DayTotal(date.min)


def _n(value: float | None) -> str:
    """Grams to one decimal at most, so an export reads back to the same totals."""
    if value is None:
        return "-"
    rounded = round(value, 1)
    return f"{rounded:,.0f}" if rounded == int(rounded) else f"{rounded:,.1f}"


def _clock(value: str | None) -> str | None:
    """'23:15' -> '11:15 PM'"""
    if not value or ":" not in value:
        return None
    hour, minute = (int(part) for part in value.split(":")[:2])
    return f"{(hour % 12) or 12}:{minute:02d} {'PM' if hour >= 12 else 'AM'}"


def _short(day: date) -> str:
    return f"{day:%a} {day:%b} {day.day}"


def _label_calories(food: dict[str, Any]) -> str:
    """The Calories cell: the original one for an imported food, rebuilt otherwise."""
    if food.get("source") == "import" and food.get("source_text") and food["basis"] == "label":
        cells = [cell.strip() for cell in food["source_text"].split("|")]
        if len(cells) >= 2 and cells[1]:
            return cells[1]
    kcal = food.get("kcal_high")
    if kcal is None or not food.get("amount"):
        return "-"
    unit = food.get("unit")
    if unit in ("g", "ml"):
        basis = f"{food['amount']:g} {unit}"
    else:
        basis = "piece" if food["amount"] == 1 else f"{food['amount']:g} pieces"
        if food.get("amount_grams"):
            basis += f" ({food['amount_grams']:g} g)"
    return f"{kcal:g} per {basis}"


def _label_notes(food: dict[str, Any]) -> str:
    if food.get("source") == "import" and food.get("source_text"):
        cells = [cell.strip() for cell in food["source_text"].split("|")]
        if len(cells) >= 3:
            return cells[2]
    parts = []
    if food.get("protein_g") is not None:
        parts.append(f"{food['protein_g']:g} g protein")
    if food.get("notes"):
        parts.append(food["notes"])
    if food.get("place"):
        parts.append(f"from {food['place']}")
    return ", ".join(parts)


def _estimate_line(food: dict[str, Any]) -> str:
    if food.get("source") == "import" and food.get("source_text"):
        return food["source_text"]
    described = food_from_row(food)
    if described.kcal_high is not None and described.amount_grams:
        text = f"{described.kcal_high:g} per {described.amount_grams:g} g"
    elif described.piece_kcal_high is not None:
        text = f"{described.piece_kcal_high:g} each"
    else:
        text = food.get("notes") or "no numbers"
    return f"{food['name']}: {text}"


async def export_markdown(tracker: Tracker) -> str:
    store = tracker.store
    today = await tracker.today()
    (meta, rules, profile, notes, days, entries, weigh_ins, workouts, events, meals, nights) = await store.many([
        ("SELECT key, value FROM meta", ()),
        ("SELECT text FROM rules ORDER BY id", ()),
        ("SELECT key, value FROM profile ORDER BY id", ()),
        ("SELECT section, text FROM notes WHERE deleted_at IS NULL ORDER BY id", ()),
        ("SELECT * FROM days ORDER BY date", ()),
        ("SELECT * FROM entries WHERE deleted_at IS NULL ORDER BY date, position, id", ()),
        ("SELECT * FROM weigh_ins WHERE deleted_at IS NULL ORDER BY date, id", ()),
        ("SELECT * FROM workouts WHERE deleted_at IS NULL ORDER BY date, id", ()),
        ("SELECT * FROM events WHERE deleted_at IS NULL ORDER BY date, id", ()),
        ("SELECT name, items FROM meals ORDER BY name", ()),
        ("SELECT * FROM sleep WHERE deleted_at IS NULL ORDER BY date", ()),
    ])
    foods = await tracker.food_rows()
    info = {row["key"]: row["value"] for row in meta}
    totals = analytics.day_totals(entries, days)
    stated = {row["date"]: row for row in days}
    # A morning weigh-in or a workout on a day with no food yet still gets its summary row.
    all_days = sorted(
        set(totals)
        | {date.fromisoformat(w["date"]) for w in weigh_ins if w["kind"] in ("morning", "daytime")}
        | {date.fromisoformat(w["date"]) for w in workouts}
    )

    out = [f"# {info.get('last_import_title') or 'Calorie Log'}", ""]
    out.append(f"Last updated: {today:%A}, {today:%B} {today.day}, {today.year}. Exported from the calorie tracker.")
    out.append("")

    out += ["## How to continue this log (instructions for the assistant)", ""]
    out += [f"- {row['text']}" for row in rules] or ["- Round estimates up. Exercise is noted but not eaten back."]
    out.append("")

    if profile:
        out += ["## Profile", ""]
        out += [f"- {row['key']}: {row['value']}" if row["key"] else f"- {row['value']}" for row in profile]
        out.append("")

    # The summary table: one row per day, macros from the totals.
    by_day_weights: dict[str, list[dict]] = {}
    for weigh in weigh_ins:
        by_day_weights.setdefault(weigh["date"], []).append(weigh)
    by_day_workouts: dict[str, list[dict]] = {}
    for workout in workouts:
        by_day_workouts.setdefault(workout["date"], []).append(workout)
    others: list[dict] = []
    out += [
        "## Daily summary",
        "",
        "| Date | Morning weight (lb) | Calories | Protein (g) | Fat (g) | Carbs (g) | Fibre (g) | Exercise |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for day in all_days:
        key = day.isoformat()
        total = totals.get(day, NO_FOOD)
        weights = by_day_weights.pop(key, [])
        chosen = next((w for w in weights if w["kind"] == "morning"), None) or next(
            (w for w in weights if w["kind"] == "daytime"), None
        )
        others += [w for w in weights if w is not chosen]
        weight = "-"
        if chosen:
            weight = f"{chosen['lb']:g}"
            note = chosen.get("note")
            if chosen["kind"] == "daytime" and "daytime" not in (note or "").lower():
                note = f"daytime, {note}" if note else "daytime"
            if note:
                weight += f" ({note})"
        kcal = f"{total.kcal:,}" if day in totals else "-"
        if (stated.get(key) or {}).get("kcal_adjust"):
            kcal += " (rounded up)"
        exercise = "; ".join(
            w["summary"]
            + (f", {hours_text(w['minutes'] / 60)}" if w.get("minutes") else "")
            + (f" (about {w['kcal_estimate']})" if w.get("kcal_estimate") and "(about" not in w["summary"] else "")
            for w in by_day_workouts.get(key, [])
        ) or "-"
        out.append(
            f"| {_short(day)} | {weight} | {kcal} | {_n(total.protein_g)} | {_n(total.fat_g)} | "
            f"{_n(total.carbs_g)} | {_n(total.fibre_g)} | {exercise} |"
        )
    out.append("")
    others += [w for weights in by_day_weights.values() for w in weights]
    for weigh in others:
        when = date.fromisoformat(weigh["date"])
        clock = _clock(weigh.get("time"))
        if clock:
            line = f"Other weight note: {weigh['lb']:g} lb at {clock} on {when:%b} {when.day}"
            out.append(line + (f", {weigh['note']}." if weigh.get("note") else "."))
            out.append("")

    out += ["## Daily detail", ""]
    for day in sorted(totals):
        key = day.isoformat()
        total = totals[day]
        row = stated.get(key) or {}
        header = f"### {_short(day)} - "
        if row.get("kcal_adjust"):
            header += f"logged {total.kcal:,} kcal"
        else:
            header += f"{total.kcal:,} kcal"
        if row.get("note"):
            header += f" ({row['note']})"
        elif total.likely_low != total.kcal or total.likely_high != total.kcal:
            header += f" (real total likely {total.likely_low:,} to {total.likely_high:,})"
        out.append(header)
        for entry in (e for e in entries if e["date"] == key):
            line = f"- {entry['text']}: {entry['kcal']:,}"
            note = entry.get("note")
            if entry.get("kcal_likely_low") is not None and not (note and "likely" in note):
                low, high = entry["kcal_likely_low"], entry["kcal_likely_high"]
                likely = f"likely {low:,}" if low == high else f"likely {low:,} to {high:,}"
                note = f"{note}; {likely}" if note else likely
            if note:
                line += f" ({note})"
            out.append(line)
        for workout in by_day_workouts.get(key, []):
            for detail in (workout.get("details") or "").splitlines():
                if detail.strip() and EXERCISE.match(detail.strip()):
                    out.append(f"- {detail.strip()}")
        out.append("")

    # What the daily detail can't hold: lines it would read as food, and days without any.
    details = [
        f"- {_short(day)}: {line.strip()}"
        for day in all_days
        for workout in by_day_workouts.get(day.isoformat(), [])
        for line in (workout.get("details") or "").splitlines()
        if line.strip() and not (day in totals and EXERCISE.match(line.strip()))
    ]
    if details:
        out += ["## Workout details", "", *details, ""]

    if nights:
        out += ["## Sleep (by the day they woke up)", ""]
        for night in nights:
            line = f"- {_short(date.fromisoformat(night['date']))}: {night_text(night)}"
            out.append(line + (f". {night['note']}" if night.get("note") else ""))
        out.append("")

    labels = [f for f in foods if f["basis"] == "label"]
    if labels:
        out += ["## Food reference (from labels)", "", "| Food | Calories | Notes |", "|---|---|---|"]
        out += [f"| {f['name']} | {_label_calories(f)} | {_label_notes(f)} |" for f in labels]
        out.append("")
    estimates = [f for f in foods if f["basis"] == "estimate"]
    if estimates:
        out += ["## Estimates used for unlabelled food", ""]
        out += [f"- {_estimate_line(f)}" for f in estimates]
        out.append("")

    plans = [
        n["text"] for n in notes
        if n["section"] and n["section"] != "Header" and not n["section"].startswith("Daily detail")
    ]
    later = [e for e in events if e.get("source") != "import"]
    if plans or later or meals:
        out += ["## Notes and plans", ""]
        out += [f"- {text}" for text in plans]
        for event in later:
            when = date.fromisoformat(event["date"])
            out.append(f"- {event['text'].rstrip('.')} (on {when:%b} {when.day})")
        for meal in meals:
            items = "; ".join(str(item.get("food")) for item in json.loads(meal["items"]))
            out.append(f"- Saved meal \"{meal['name']}\": {items}")
        out.append("")
    return "\n".join(out).rstrip() + "\n"
