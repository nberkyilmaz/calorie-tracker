"""Checks run on every import, so a mistake in the log shows up the day it is made."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date

from .foods import Food
from .parse import WEEKDAYS, Entry, Log
from .text import short_date

# An entry more than this far under its label or estimate is worth a second look.
UNDER_TOLERANCE = 0.05


@dataclass
class Finding:
    level: str  # "ok", "look" or "error"
    check: str
    message: str
    items: list[str] = field(default_factory=list)
    dates: list[date] = field(default_factory=list)


def run(log: Log) -> list[Finding]:
    findings = [
        _sums(log),
        _summary_matches_detail(log),
        _weekdays(log),
        _under_label(log),
    ]
    if log.warnings:
        findings.append(Finding("look", "parser", "lines the importer kept as notes:", list(log.warnings)))
    return [f for f in findings if f]


def expected_for(entry: Entry, food: Food) -> tuple[float, float] | None:
    count = entry.count
    nothing_stated = entry.grams is None and entry.ml_low is None and count is None
    if nothing_stated and food.unit == "piece" and food.amount == 1:
        count = 1  # "Reese's protein bar: 240" means one bar
    return food.expected_kcal(entry.grams, entry.ml_low, entry.ml_high, count)


def _sums(log: Log) -> Finding | None:
    if not log.days:
        return Finding("error", "sums", "the log has no days in its daily detail")
    rounded, wrong, dates = [], [], []
    for day in log.days:
        items = sum(entry.kcal for entry in day.entries)
        if items == day.kcal:
            continue
        if day.kcal > items and day.note and "rounded up" in day.note.lower():
            rounded.append(f"{short_date(day.date)} rounded up from {items:,} to {day.kcal:,}")
        else:
            wrong.append(f"{short_date(day.date)}: the items add up to {items:,}, the day says {day.kcal:,}")
            dates.append(day.date)
    if wrong:
        return Finding("error", "sums", "some days don't add up:", wrong + rounded, dates)
    message = "every day's items add up to its total"
    if rounded:
        message += f" ({'; '.join(rounded)})"
    return Finding("ok", "sums", message)


def _summary_matches_detail(log: Log) -> Finding | None:
    if not log.summary:
        return Finding("look", "summary", "no daily summary table found")
    problems, level, dates = [], "ok", []
    by_date = {row.date: row for row in log.summary}
    detail_dates = Counter(day.date for day in log.days)
    for day_date, times in detail_dates.items():
        if times > 1:
            problems.append(f"{short_date(day_date)} appears {times} times in the daily detail")
            level = "error"
            dates.append(day_date)
    for day in log.days:
        row = by_date.get(day.date)
        if row is None:
            problems.append(f"{short_date(day.date)} is in the daily detail but not in the summary table")
            level = "error" if level == "error" else "look"
        elif row.kcal is not None and row.kcal != day.kcal:
            problems.append(
                f"{short_date(day.date)}: the summary table says {row.kcal:,}, the daily detail {day.kcal:,}"
            )
            level = "error"
            dates.append(day.date)
    for row in log.summary:
        if row.kcal is not None and row.date not in detail_dates:  # no calories: only a weigh-in or a workout
            problems.append(f"{short_date(row.date)} is in the summary table but has no daily detail")
            level = "error" if level == "error" else "look"
    if problems:
        return Finding(level, "summary", "the summary table and the daily detail disagree:", problems, dates)
    return Finding("ok", "summary", "the summary table matches the daily detail")


def _weekdays(log: Log) -> Finding | None:
    wrong, dates = [], []
    seen = set()
    for when, written in [(d.date, d.weekday) for d in log.days] + [(r.date, r.weekday) for r in log.summary]:
        actual = WEEKDAYS[when.weekday()]
        if written[:3].lower() != actual and (when, written) not in seen:
            seen.add((when, written))
            wrong.append(f"{short_date(when)} {when.year} is a {when:%A}, but the log says {written}")
            dates.append(when)
    if wrong:
        return Finding("error", "weekdays", "some weekdays don't match their dates:", wrong, dates)
    return Finding("ok", "weekdays", "the weekdays match the dates")


def _under_label(log: Log) -> Finding | None:
    foods = {food.id: food for food in log.foods}
    checked, flagged, dates = 0, [], []
    for entry in log.entries():
        food = foods.get(entry.food_id)
        if food is None:
            continue
        expected = expected_for(entry, food)
        if expected is None:
            continue
        checked += 1
        if entry.kcal < expected[0] * (1 - UNDER_TOLERANCE):
            source = "the label" if food.basis == "label" else "the estimate"
            flagged.append(
                f"{short_date(entry.date)}  {entry.text}: logged {entry.kcal:,}, {source} gives {round(expected[0]):,}"
            )
            dates.append(entry.date)
    if not checked:
        return None
    if flagged:
        return Finding(
            "look",
            "under label",
            f"{len(flagged)} of {checked} entries checked came in more than "
            f"{UNDER_TOLERANCE:.0%} under their label or estimate:",
            flagged,
            dates,
        )
    return Finding("ok", "under label", f"none of the {checked} entries checked came in under its label or estimate")
