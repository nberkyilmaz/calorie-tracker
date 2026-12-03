"""Turn a parsed log into rows. The same statements fill the local SQLite file and,
rendered as SQL text, the D1 database.

An import replaces what the last import wrote (rows with source 'import') and leaves
everything logged since by voice or on the dashboard alone.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone

from . import checks as checks_module
from .checks import Finding
from .parse import Log, link_foods, parse
from .store import Statement
from .text import to_number

IMPORTED_TABLES = ["entries", "weigh_ins", "workouts", "events", "sleep", "days", "rules", "profile", "notes"]

# Read from the rules and the profile when the log states them.
SETTING_PATTERNS = [
    ("target_kcal", r"target\s+is\s+(?P<a>\d[\d,]*)\s*kcal"),
    ("target_kcal", r"^Target:\s*(?P<a>\d[\d,]*)\s*kcal"),
    ("maintenance_kcal", r"maintenance:\s*(?P<a>\d[\d,]*)(?:\s*to\s*(?P<b>\d[\d,]*))?"),
    ("protein_target_g", r"Protein target:\s*(?P<a>\d+)(?:\s*to\s*(?P<b>\d+))?\s*g"),
    ("goal_kg", r"Goal weight:\s*(?P<a>\d+(?:\.\d+)?)\s*kg"),
    ("height_cm", r"\((?P<a>\d{3})\s*cm\)"),
]
LIMIT = re.compile(
    r"max(?:imum)?\s+(?P<max>\d+)\s+(?P<unit>[a-z]+)\s+of\s+(?P<word>[a-z]+)\s+per\s+(?P<period>week|day)", re.I
)
LIFT_GOAL = re.compile(
    r"(?P<lift>bench press|squat|deadlift|overhead press)\s+(?:of\s+)?(?P<lb>\d{2,3})\s*lb", re.I
)
FRIEND_FORMAT = re.compile(r'"(?P<format>Today\'s totals:[^"]+)"')


def import_text(text: str, source_name: str, year: int | None = None) -> tuple[Log, list[Finding], list[Statement]]:
    """Parse, check and turn into statements, in one go."""
    log = parse(text, year=year)
    link_foods(log)
    findings = checks_module.run(log)
    return log, findings, statements_for(log, findings, source_name, text)


def settings_from(log: Log) -> dict[str, str]:
    lines = log.rules + [f"{key}: {value}" if key else value for key, value in log.profile]
    found: dict[str, str] = {}
    for key, pattern in SETTING_PATTERNS:
        if key in found:
            continue
        for line in lines:
            if match := re.search(pattern, line, re.I):
                low = to_number(match["a"])
                high = to_number(match["b"]) if "b" in match.groupdict() and match["b"] else None
                found[key] = _number_text(low) if high is None else f"{_number_text(low)}-{_number_text(high)}"
                break
    limits = []
    for line in lines:
        for match in LIMIT.finditer(line):
            limits.append(
                {
                    "word": match["word"].lower(),
                    "max": int(match["max"]),
                    "unit": match["unit"].lower(),
                    "period": match["period"].lower(),
                    "rule": line,
                }
            )
    if limits:
        found["weekly_limits"] = json.dumps(limits)
    goals = {}
    for line in lines:
        for match in LIFT_GOAL.finditer(line):
            goals[match["lift"].lower()] = float(match["lb"])
    if goals:
        found["lift_goals"] = json.dumps(goals)
    for line in log.rules:
        if match := FRIEND_FORMAT.search(line):
            found["friend_message_format"] = match["format"]
            break
    return found


def _number_text(value: float) -> str:
    return str(int(value)) if value == int(value) else str(value)


def statements_for(log: Log, findings: list[Finding], source_name: str, source_text: str) -> list[Statement]:
    out: list[Statement] = []
    for table in IMPORTED_TABLES:
        out.append((f"DELETE FROM {table} WHERE source = 'import'", ()))
    out.append(("DELETE FROM checks", ()))

    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    meta = {
        "last_import_at": now,
        "last_import_source": source_name,
        "last_import_sha256": hashlib.sha256(source_text.encode("utf-8")).hexdigest(),
        "last_import_title": log.title or "",
        "last_import_updated": log.updated_text or "",
        "last_import_markdown": source_text,
    }
    for key, value in meta.items():
        out.append(
            (
                "INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
        )

    for key, value in settings_from(log).items():
        out.append(
            (
                "INSERT INTO settings (key, value, source, updated_at) VALUES (?, ?, 'import', ?) "
                "ON CONFLICT (key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at "
                "WHERE settings.source = 'import'",
                (key, value, now),
            )
        )

    for text in log.rules:
        out.append(("INSERT INTO rules (text, source) VALUES (?, 'import')", (text,)))
    for key, value in log.profile:
        out.append(("INSERT INTO profile (key, value, source) VALUES (?, ?, 'import')", (key, value)))
    for section, text in log.notes:
        out.append(("INSERT INTO notes (section, text, source) VALUES (?, ?, 'import')", (section, text)))

    # Foods are updated in place rather than replaced: entries logged by voice may point at them.
    for food in log.foods:
        out.append(
            (
                "INSERT INTO foods (name, basis, kcal_low, kcal_high, amount, unit, amount_grams, pieces, "
                "piece_kcal_low, piece_kcal_high, protein_g, fat_g, carbs_g, fibre_g, salty, notes, "
                "source_text, source) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'import') "
                "ON CONFLICT (source, name) DO UPDATE SET basis = excluded.basis, kcal_low = excluded.kcal_low, "
                "kcal_high = excluded.kcal_high, amount = excluded.amount, unit = excluded.unit, "
                "amount_grams = excluded.amount_grams, pieces = excluded.pieces, "
                "piece_kcal_low = excluded.piece_kcal_low, piece_kcal_high = excluded.piece_kcal_high, "
                "protein_g = excluded.protein_g, fat_g = excluded.fat_g, carbs_g = excluded.carbs_g, "
                "fibre_g = excluded.fibre_g, salty = excluded.salty, notes = excluded.notes, "
                "source_text = excluded.source_text",
                (
                    food.name,
                    food.basis,
                    food.kcal_low,
                    food.kcal_high,
                    food.amount,
                    food.unit,
                    food.amount_grams,
                    food.pieces,
                    food.piece_kcal_low,
                    food.piece_kcal_high,
                    food.protein_g,
                    food.fat_g,
                    food.carbs_g,
                    food.fibre_g,
                    1 if food.salty else 0,
                    food.notes,
                    food.source_text,
                ),
            )
        )

    summary = {row.date: row for row in log.summary}
    day_dates = [day.date for day in log.days] + [d for d in summary if d not in {x.date for x in log.days}]
    days = {day.date: day for day in log.days}
    for when in day_dates:
        day = days.get(when)
        row = summary.get(when)
        if day is None and row.kcal is None:
            continue  # only a weigh-in or a workout: no food yet is not a day of 0 kcal
        items = sum(entry.kcal for entry in day.entries) if day else 0
        stated = day.kcal if day else (row.kcal if row else None)
        out.append(
            (
                "INSERT INTO days (date, weekday, kcal_stated, kcal_adjust, kcal_likely_low, kcal_likely_high, "
                "protein_g, fat_g, carbs_g, fibre_g, note, source) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'import')",
                (
                    when.isoformat(),
                    (day.weekday if day else row.weekday if row else None),
                    stated,
                    (stated - items) if stated is not None else 0,
                    day.likely_low if day else None,
                    day.likely_high if day else None,
                    row.protein_g if row else None,
                    row.fat_g if row else None,
                    row.carbs_g if row else None,
                    row.fibre_g if row else None,
                    day.note if day else (row.kcal_note if row else None),
                ),
            )
        )

    names = {food.id: food.name for food in log.foods}
    for entry in log.entries():
        food_name = names.get(entry.food_id)
        out.append(
            (
                "INSERT INTO entries (date, position, name, text, kcal, kcal_likely_low, kcal_likely_high, grams, "
                "ml_low, ml_high, count, food_id, note, source) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
                "(SELECT id FROM foods WHERE source = 'import' AND name = ?), ?, 'import')",
                (
                    entry.date.isoformat(),
                    entry.position,
                    entry.name,
                    entry.text,
                    entry.kcal,
                    entry.likely_low,
                    entry.likely_high,
                    entry.grams,
                    entry.ml_low,
                    entry.ml_high,
                    entry.count,
                    food_name,
                    entry.note,
                ),
            )
        )

    for weigh in log.weigh_ins:
        out.append(
            (
                "INSERT INTO weigh_ins (date, time, lb, kind, note, source) VALUES (?, ?, ?, ?, ?, 'import')",
                (weigh.date.isoformat(), weigh.time, weigh.lb, weigh.kind, weigh.note),
            )
        )

    workouts: dict = {}
    for row in log.summary:
        if row.exercise:
            workouts[row.date] = {"summary": row.exercise, "kcal": row.exercise_kcal, "details": []}
    for day in log.days:
        if day.exercise:
            slot = workouts.setdefault(day.date, {"summary": day.exercise[0], "kcal": None, "details": []})
            slot["details"].extend(day.exercise)
    for when, text in log.workout_details:
        workouts.setdefault(when, {"summary": text, "kcal": None, "details": []})["details"].append(text)
    for when in sorted(workouts):
        slot = workouts[when]
        out.append(
            (
                "INSERT INTO workouts (date, summary, kcal_estimate, details, source) VALUES (?, ?, ?, ?, 'import')",
                (when.isoformat(), slot["summary"], slot["kcal"], "\n".join(slot["details"]) or None),
            )
        )

    for night in log.nights:
        out.append(
            (
                "INSERT INTO sleep (date, asleep, awake, hours, feel, note, source) VALUES (?, ?, ?, ?, ?, ?, 'import')",
                (night.date.isoformat(), night.asleep, night.awake, night.hours, night.feel, night.note),
            )
        )

    for event in log.events:
        out.append(
            (
                "INSERT INTO events (date, text, section, source) VALUES (?, ?, ?, 'import')",
                (event.date.isoformat(), event.text, event.section),
            )
        )

    for finding in findings:
        for item in finding.items or [None]:
            out.append(
                (
                    "INSERT INTO checks (check_name, level, message, item) VALUES (?, ?, ?, ?)",
                    (finding.check, finding.level, finding.message, item),
                )
            )
    return out
