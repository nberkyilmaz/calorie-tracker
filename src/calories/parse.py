"""Read the Markdown log exported from the chat into plain records.

The parser is strict about what it relies on (dates, calories, tables) and keeps
everything else as text. When it can't tell where a line belongs, it says so in
`Log.warnings` instead of dropping the line.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from .foods import Food, match_food, parse_estimate, parse_label_row
from .text import split_top_level, to_int, to_number

MONTH_NAMES = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
MONTHS = {name: number for number, name in enumerate(MONTH_NAMES, start=1)}
WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]

_MONTH = r"(?P<mon>Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?"
_DAY_DATE = r"(?P<dow>Mon|Tue|Wed|Thu|Fri|Sat|Sun)[a-z]*\.?\s+" + _MONTH + r"\s+(?P<d>\d{1,2})"

DAY_HEADING = re.compile(
    _DAY_DATE + r"\s*[-–—]\s*(?:logged\s+)?(?P<kcal>\d[\d,]*)\s*kcal\b\s*(?:\((?P<note>.*)\))?\s*$", re.I
)
SUMMARY_DATE = re.compile(r"^" + _DAY_DATE + r"$", re.I)
WORKOUT_DETAIL = re.compile(r"^" + _DAY_DATE + r":\s*(?P<text>.+)$", re.I)
NIGHT = re.compile(
    r"^" + _DAY_DATE + r":\s*(?P<h>\d+) h(?: (?P<min>\d+) min)?(?: \((?P<asleep>\d\d:\d\d) to (?P<awake>\d\d:\d\d)\))?"
    r"(?:, felt (?P<feel>[1-5]) of 5)?(?:\. (?P<note>.+))?$", re.I
)
ENTRY = re.compile(r"^(?P<text>.+):\s*(?P<kcal>\d[\d,]*)(?:\s*kcal)?\s*(?:\((?P<note>.*)\))?\s*$")
LIKELY = re.compile(r"likely\s+(?:about\s+)?(?P<lo>\d[\d,]*)(?:\s*(?:to|-|–)\s*(?P<hi>\d[\d,]*))?", re.I)
EXERCISE = re.compile(
    r"^(?:gym|walk|run|jog|soccer|football|e-?bike|bike|cycl|swim|bowling|table tennis|hike|yoga)", re.I
)
EVENT_DATE = re.compile(r"\b(?:since|on|from)\s+" + _MONTH + r"\s+(?P<d>\d{1,2})\b", re.I)
OTHER_WEIGHT = re.compile(
    r"(?P<lb>\d{2,3}(?:\.\d+)?)\s*lb\s+at\s+(?P<time>\d{1,2}:\d{2}\s*[AP]M)\s+on\s+"
    + _MONTH
    + r"\s+(?P<d>\d{1,2})(?:,\s*(?P<note>.+?))?\.?\s*$",
    re.I,
)
UPDATED = re.compile(r"Last updated:\s*(?P<text>.+)$", re.I)
UPDATED_DATE = re.compile(
    r"(?P<mon>January|February|March|April|May|June|July|August|September|October|November|December)"
    r"\s+(?P<d>\d{1,2}),\s*(?P<y>\d{4})",
    re.I,
)
# Units written short or said in full: '50 grams' of dates must never read as 50 dates.
_G = r"(?:g|gr|grams?)"
_ML = r"(?:ml|millilit(?:re|er)s?)"
GRAMS = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*" + _G + r"\b", re.I)
ML = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)(?:\s*to\s*(\d+(?:\.\d+)?))?\s*" + _ML + r"\b", re.I)
MEASURED = re.compile(
    r"\d\s*(?:" + _G + "|" + _ML + r"|kg|kilos?|kilograms?|lbs?|pounds?|oz|ounces?|cups?|l|lit(?:re|er)s?)\b", re.I
)
LEADING_MEASURE = re.compile(r"^\d+(?:\.\d+)?\s*(?:" + _G + "|" + _ML + r")\s+(?:of\s+)?(?P<rest>[^\W\d].*)$", re.I)
COUNT = re.compile(r"^\s*(\d+(?:\.\d+)?)\b")
# Speech-to-text writes small amounts as words as often as digits.
WORD_NUMBERS = {
    "half": 0.5, "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "a couple of": 2,
}
EXERCISE_KCAL = re.compile(r"\((?:about\s+)?(\d[\d,]*)\)\s*$")


@dataclass
class Entry:
    date: date
    position: int
    text: str  # everything before the calories, as written
    name: str  # the part before the first comma
    kcal: int  # as logged: rounded up when it was an estimate
    likely_low: int | None = None
    likely_high: int | None = None
    note: str | None = None  # the bracket after the calories
    grams: float | None = None
    ml_low: float | None = None
    ml_high: float | None = None
    count: float | None = None
    food_id: int | None = None


@dataclass
class Day:
    date: date
    weekday: str
    kcal: int  # the day's total as the log states it
    note: str | None = None
    likely_low: int | None = None
    likely_high: int | None = None
    entries: list[Entry] = field(default_factory=list)
    exercise: list[str] = field(default_factory=list)


@dataclass
class SummaryRow:
    date: date
    weekday: str
    weight_lb: float | None
    weight_note: str | None
    kcal: int | None
    kcal_note: str | None
    protein_g: float | None
    fat_g: float | None
    carbs_g: float | None
    fibre_g: float | None
    exercise: str | None
    exercise_kcal: int | None


@dataclass
class WeighIn:
    date: date
    lb: float
    kind: str  # "morning", "daytime" or "other"
    time: str | None = None
    note: str | None = None


@dataclass
class Night:
    date: date  # the day they woke up
    hours: float
    asleep: str | None = None
    awake: str | None = None
    feel: int | None = None
    note: str | None = None


@dataclass
class Event:
    date: date
    text: str
    section: str


@dataclass
class Log:
    title: str | None = None
    updated_text: str | None = None
    updated: date | None = None
    rules: list[str] = field(default_factory=list)
    profile: list[tuple[str | None, str]] = field(default_factory=list)
    summary: list[SummaryRow] = field(default_factory=list)
    weigh_ins: list[WeighIn] = field(default_factory=list)
    days: list[Day] = field(default_factory=list)
    workout_details: list[tuple[date, str]] = field(default_factory=list)
    nights: list[Night] = field(default_factory=list)
    foods: list[Food] = field(default_factory=list)
    notes: list[tuple[str, str]] = field(default_factory=list)
    events: list[Event] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def entries(self) -> list[Entry]:
        return [entry for day in self.days for entry in day.entries]

    def food(self, food_id: int | None) -> Food | None:
        return next((f for f in self.foods if f.id == food_id), None)


class DateResolver:
    """Turns 'Nov 18' into a full date. The log leaves out the year, so it comes from the
    'Last updated' line, and a date well after that line belongs to the year before."""

    def __init__(self, updated: date | None, year: int | None = None):
        self.updated = updated
        self.year = year or (updated.year if updated else date.today().year)

    def resolve(self, month: str, day: str) -> date:
        number = MONTHS[month[:3].lower()]
        result = date(self.year, number, int(day))
        if self.updated and result > self.updated + timedelta(days=7):
            result = date(self.year - 1, number, int(day))
        return result


def parse(text: str, year: int | None = None) -> Log:
    log = Log()
    title, preamble, sections = _split_sections(text)
    log.title = title
    for line in preamble:
        if match := UPDATED.search(line):
            log.updated_text = match["text"].strip()
            if found := UPDATED_DATE.search(match["text"]):
                log.updated = date(int(found["y"]), MONTHS[found["mon"][:3].lower()], int(found["d"]))
        elif line.strip():
            log.notes.append(("Header", line.strip()))
    dates = DateResolver(log.updated, year)
    handlers = {
        "rules": _rules,
        "profile": _profile,
        "summary": _summary,
        "detail": _detail,
        "workouts": _workouts,
        "sleep": _sleep,
        "labels": _labels,
        "estimates": _estimates,
        "notes": _notes,
    }
    for heading, lines in sections:
        handlers.get(_section_kind(heading), _other)(log, heading, lines, dates)
    return log


def link_foods(log: Log) -> None:
    """Point each entry at the food it is about, where one fits."""
    for entry in log.entries():
        food = match_food(entry.name, entry.text, log.foods)
        entry.food_id = food.id if food else None


# --- sections ---------------------------------------------------------------


def _split_sections(text: str) -> tuple[str | None, list[str], list[tuple[str, list[str]]]]:
    title = None
    preamble: list[str] = []
    sections: list[tuple[str, list[str]]] = []
    for raw in text.splitlines():
        line = raw.rstrip()
        if line.startswith("## "):
            sections.append((line[3:].strip(), []))
        elif line.startswith("# ") and title is None and not sections:
            title = line[2:].strip()
        elif sections:
            sections[-1][1].append(line)
        else:
            preamble.append(line)
    return title, preamble, sections


def _section_kind(heading: str) -> str:
    lowered = heading.lower()
    for key, kind in [
        ("how to continue", "rules"),
        ("rules", "rules"),
        ("profile", "profile"),
        ("workout details", "workouts"),
        ("sleep", "sleep"),
        ("daily summary", "summary"),
        ("daily detail", "detail"),
        ("food reference", "labels"),
        ("estimates", "estimates"),
        ("notes", "notes"),
    ]:
        if key in lowered:
            return kind
    return "other"


def _items(lines: list[str]):
    """Bullets and plain paragraphs, skipping tables and blank lines."""
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("|"):
            continue
        if stripped.startswith(("- ", "* ")):
            yield "bullet", stripped[2:].strip()
        else:
            yield "text", stripped


def _table(lines: list[str]) -> tuple[list[str] | None, list[list[str]]]:
    rows = [
        [cell.strip() for cell in line.strip().strip("|").split("|")]
        for line in lines
        if line.strip().startswith("|")
    ]
    rows = [row for row in rows if not all(re.fullmatch(r":?-{3,}:?", cell) for cell in row)]
    if not rows:
        return None, []
    return rows[0], rows[1:]


def _column(header: list[str], *keys: str) -> int | None:
    for index, name in enumerate(header):
        if any(key in name.lower() for key in keys):
            return index
    return None


def _blank(cell: str | None) -> bool:
    return cell is None or cell.strip() in ("", "-", "–", "—")


def _number_and_note(cell: str) -> tuple[float | None, str | None, bool]:
    """'168.2 (after breakfast)' -> (168.2, 'after breakfast', True)."""
    if _blank(cell):
        return None, None, True
    match = re.match(r"^(?P<num>\d[\d,]*(?:\.\d+)?)\s*(?:\((?P<note>.*)\))?$", cell.strip())
    if not match:
        return None, cell.strip(), False
    return to_number(match["num"]), match["note"], True


def _likely(note: str | None) -> tuple[int | None, int | None]:
    if not note or not (match := LIKELY.search(note)):
        return None, None
    low = to_int(match["lo"])
    return low, to_int(match["hi"]) if match["hi"] else low


def _find_events(log: Log, text: str, section: str, dates: DateResolver) -> None:
    for match in EVENT_DATE.finditer(text):
        log.events.append(Event(dates.resolve(match["mon"], match["d"]), text, section))


def _to_24h(clock: str) -> str:
    match = re.match(r"(\d{1,2}):(\d{2})\s*([AP]M)", clock.strip(), re.I)
    if not match:
        return clock
    hour = int(match[1]) % 12 + (12 if match[3].upper() == "PM" else 0)
    return f"{hour:02d}:{match[2]}"


def quantities(text: str) -> tuple[float | None, float | None, float | None, float | None]:
    """Grams, millilitres (a range) and a count, when the entry states them plainly.

    Grams only when exactly one weight is given: '239 g meat (290 g minus 51 g bones)'
    is left for a person to read.
    """
    grams = GRAMS.findall(text)
    weight = float(grams[0]) if len(grams) == 1 else None
    ml_low = ml_high = None
    volumes = ML.findall(text)
    if len(volumes) == 1:
        low, high = volumes[0]
        ml_low = float(low)
        ml_high = float(high) if high else ml_low
    count = None
    parts = split_top_level(text)
    if len(parts) > 1:
        part = re.sub(r"\([^)]*\)", "", parts[1])
        if not MEASURED.search(part):
            if match := COUNT.match(part):
                count = float(match[1])
            else:
                lowered = part.strip().lower()
                for word, value in sorted(WORD_NUMBERS.items(), key=lambda pair: -len(pair[0])):
                    if lowered == word or lowered.startswith(word + " "):
                        count = float(value)
                        break
    return weight, ml_low, ml_high, count


LEADING_COUNT = re.compile(
    r"^(?P<n>\d+(?:\.\d+)?|half|a couple of|" + "|".join(w for w in WORD_NUMBERS if " " not in w and w != "half")
    + r")\s+(?:an?\s+)?(?P<rest>[^\W\d].*)$",
    re.I,
)


def leading_count(name: str) -> tuple[float | None, str] | None:
    """'Two eggs' -> (2, 'Eggs'), the way an amount is said. A weight or a volume isn't a count:
    '150 grams of Greek yoghurt' -> (None, 'Greek yoghurt')."""
    if match := LEADING_MEASURE.match(name.strip()):
        rest = match["rest"].strip()
        return None, rest[:1].upper() + rest[1:]
    if MEASURED.search(name) or not (match := LEADING_COUNT.match(name.strip())):
        return None
    word, rest = match["n"].lower(), match["rest"].strip()
    count = WORD_NUMBERS[word] if word in WORD_NUMBERS else float(word)
    return float(count), rest[:1].upper() + rest[1:]


def trailing_count(text: str) -> float | None:
    """'Egg, cooked without oil, 2' -> 2"""
    last = split_top_level(text)[-1].strip()
    return float(last) if re.fullmatch(r"\d+(?:\.\d+)?", last) else None


def _rules(log: Log, heading: str, lines: list[str], dates: DateResolver) -> None:
    for kind, text in _items(lines):
        if kind == "bullet":
            log.rules.append(text)
        else:
            log.notes.append((heading, text))


def _profile(log: Log, heading: str, lines: list[str], dates: DateResolver) -> None:
    for kind, text in _items(lines):
        key, sep, value = text.partition(": ")
        if kind == "bullet" and sep and len(key) <= 40:
            log.profile.append((key.strip(), value.strip()))
        else:
            log.profile.append((None, text))
        _find_events(log, text, heading, dates)


def _summary(log: Log, heading: str, lines: list[str], dates: DateResolver) -> None:
    header, rows = _table(lines)
    if header:
        columns = {
            "date": _column(header, "date"),
            "weight": _column(header, "weight"),
            "kcal": _column(header, "calorie", "kcal"),
            "protein": _column(header, "protein"),
            "fat": _column(header, "fat"),
            "carbs": _column(header, "carb"),
            "fibre": _column(header, "fib"),
            "exercise": _column(header, "exercise", "activity"),
        }

        for cells in rows:
            def cell(name: str) -> str:
                index = columns[name]
                return cells[index] if index is not None and index < len(cells) else ""

            match = SUMMARY_DATE.match(cell("date"))
            if not match:
                log.warnings.append(f"Daily summary: could not read the date in '{' | '.join(cells)}'")
                continue
            day = dates.resolve(match["mon"], match["d"])
            values = {}
            for name in ("weight", "kcal", "protein", "fat", "carbs", "fibre"):
                number, note, ok = _number_and_note(cell(name))
                if not ok:
                    log.warnings.append(f"Daily summary, {match[0]}: could not read {name} '{cell(name)}'")
                values[name] = (number, note)
            exercise = None if _blank(cell("exercise")) else cell("exercise")
            exercise_kcal = None
            if exercise and (found := EXERCISE_KCAL.search(exercise)):
                exercise_kcal = to_int(found[1])
            weight, weight_note = values["weight"]
            kcal, kcal_note = values["kcal"]
            log.summary.append(
                SummaryRow(
                    day,
                    match["dow"],
                    weight,
                    weight_note,
                    int(kcal) if kcal is not None else None,
                    kcal_note,
                    values["protein"][0],
                    values["fat"][0],
                    values["carbs"][0],
                    values["fibre"][0],
                    exercise,
                    exercise_kcal,
                )
            )
            if weight is not None:
                kind = "daytime" if weight_note and "daytime" in weight_note.lower() else "morning"
                log.weigh_ins.append(WeighIn(day, weight, kind, None, weight_note))
    for _, text in _items(lines):
        if match := OTHER_WEIGHT.search(text):
            log.weigh_ins.append(
                WeighIn(
                    dates.resolve(match["mon"], match["d"]),
                    float(match["lb"]),
                    "other",
                    _to_24h(match["time"]),
                    match["note"],
                )
            )
        else:
            log.notes.append((heading, text))


def _detail(log: Log, heading: str, lines: list[str], dates: DateResolver) -> None:
    current: Day | None = None
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("### "):
            title = stripped[4:].strip()
            match = DAY_HEADING.match(title)
            if not match:
                log.warnings.append(f"Daily detail: could not read the heading '{title}'")
                current = None
                continue
            low, high = _likely(match["note"])
            current = Day(
                dates.resolve(match["mon"], match["d"]),
                match["dow"],
                to_int(match["kcal"]),
                match["note"],
                low,
                high,
            )
            log.days.append(current)
            continue
        if current is None:
            log.notes.append((heading, stripped))
            continue
        where = f"Daily detail {current.date.isoformat()}"
        if not stripped.startswith(("- ", "* ")):
            log.notes.append((where, stripped))
            continue
        item = stripped[2:].strip()
        if EXERCISE.match(item):
            current.exercise.append(item)
            continue
        match = ENTRY.match(item)
        if not match:
            log.warnings.append(f"{where}: kept as a note, no calories found in '{item}'")
            log.notes.append((where, item))
            continue
        text = match["text"].strip()
        low, high = _likely(match["note"])
        grams, ml_low, ml_high, count = quantities(text)
        current.entries.append(
            Entry(
                current.date,
                len(current.entries) + 1,
                text,
                split_top_level(text)[0],
                to_int(match["kcal"]),
                low,
                high,
                match["note"],
                grams,
                ml_low,
                ml_high,
                count,
            )
        )


def _workouts(log: Log, heading: str, lines: list[str], dates: DateResolver) -> None:
    for _, text in _items(lines):
        if match := WORKOUT_DETAIL.match(text):
            log.workout_details.append((dates.resolve(match["mon"], match["d"]), match["text"].strip()))
        else:
            log.notes.append((heading, text))


def _sleep(log: Log, heading: str, lines: list[str], dates: DateResolver) -> None:
    for _, text in _items(lines):
        if match := NIGHT.match(text):
            hours = int(match["h"]) + int(match["min"] or 0) / 60
            log.nights.append(Night(
                dates.resolve(match["mon"], match["d"]), round(hours, 2), match["asleep"], match["awake"],
                int(match["feel"]) if match["feel"] else None, match["note"],
            ))
        else:
            log.notes.append((heading, text))


def _labels(log: Log, heading: str, lines: list[str], dates: DateResolver) -> None:
    header, rows = _table(lines)
    if header:
        name_at = _column(header, "food")
        kcal_at = _column(header, "calorie", "kcal")
        notes_at = _column(header, "note")
        for cells in rows:
            def cell(index: int | None) -> str:
                return cells[index] if index is not None and index < len(cells) else ""

            food = parse_label_row(
                len(log.foods) + 1,
                cell(name_at if name_at is not None else 0),
                cell(kcal_at),
                cell(notes_at),
                " | ".join(cells),
            )
            if food.kcal_low is None:
                log.warnings.append(f"Food reference: could not read the calories for '{food.name}'")
            log.foods.append(food)
    for _, text in _items(lines):
        log.notes.append((heading, text))


def _estimates(log: Log, heading: str, lines: list[str], dates: DateResolver) -> None:
    for kind, text in _items(lines):
        food = parse_estimate(len(log.foods) + 1, text) if kind == "bullet" else None
        if food:
            log.foods.append(food)
        else:
            log.notes.append((heading, text))


def _notes(log: Log, heading: str, lines: list[str], dates: DateResolver) -> None:
    for _, text in _items(lines):
        log.notes.append((heading, text))
        _find_events(log, text, heading, dates)


def _other(log: Log, heading: str, lines: list[str], dates: DateResolver) -> None:
    kept = 0
    for _, text in _items(lines):
        log.notes.append((heading, text))
        kept += 1
    for header, rows in [_table(lines)]:
        if header:
            for cells in [header, *rows]:
                log.notes.append((heading, " | ".join(cells)))
                kept += 1
    log.warnings.append(f"Unknown section '{heading}': kept {kept} line(s) as notes")
