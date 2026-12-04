"""What the connector and the dashboard can do. Every method returns a `Reply`: a short
text meant to be read aloud, and the same answer as data.
"""

from __future__ import annotations

import json
import math
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable

from . import analytics, lifts, machines, notes, once, phases, plan, rotation, sessions, sleep, waist
from .analytics import DayTotal, Targets
from .checks import expected_for
from .clock import local_now, parse_day, today, week_start, zone_name
from .foods import Food, match_food, words
from .parse import Entry, leading_count, quantities, trailing_count
from .reply import Reply, day_name, days_ago, short_day
from .store import Store, one
from .text import split_top_level

ROUND_TO = 5  # logged calories are rounded up to a multiple of this
UNDER_LABEL = 0.95  # a spoken number this far under the label gives way to the label


def round_up(value: float) -> int:
    return int(math.ceil(value / ROUND_TO - 1e-9) * ROUND_TO)


def kcal_text(value: float) -> str:
    return f"{math.floor(value + 0.5):,}"  # half up, as the dashboard rounds


def grams_text(value: float | None) -> str:
    return "?" if value is None else f"{round(value):,}"


def food_from_row(row: dict[str, Any]) -> Food:
    fields = {
        k: row.get(k)
        for k in (
            "kcal_low", "kcal_high", "amount", "unit", "amount_grams", "pieces", "piece_kcal_low",
            "piece_kcal_high", "protein_g", "fat_g", "carbs_g", "fibre_g", "notes",
        )
    }
    return Food(
        row["id"], row["name"], row["basis"], row.get("source_text") or "",
        salty=bool(row.get("salty")), place=row.get("place"), **fields,
    )


class Tracker:
    def __init__(self, store: Store, now: Callable[[], datetime] | None = None):
        self.store = store
        self._now = now or (lambda: datetime.now(timezone.utc))
        self._settings: dict[str, str] | None = None
        self._foods: list[dict[str, Any]] | None = None
        self._up: dict[date, bool] = {}  # whether the owner has slept and got up, on days that was asked

    # --- basics --------------------------------------------------------------

    def forget_settings(self) -> None:
        self._settings = None

    async def _load(self) -> None:
        """Settings and the food list, fetched together: nearly every tool needs both."""
        settings, foods = await self.store.many([
            ("SELECT key, value FROM settings", ()),
            ("SELECT * FROM foods ORDER BY source = 'import' DESC, id", ()),
        ])
        self._settings = {row["key"]: row["value"] for row in settings}
        self._foods = foods

    async def settings(self) -> dict[str, str]:
        if self._settings is None:
            await self._load()
        return self._settings

    async def targets(self) -> Targets:
        return analytics.targets_from(await self.settings())

    async def local_now(self) -> datetime:
        return local_now((await self.targets()).zone, self._now())

    async def today(self) -> date:
        """The day it is for the log: until the hour the owner's day ends, the one before. Logging the night
        ends it sooner."""
        targets = await self.targets()
        calendar = (await self.local_now()).date()
        current = today(targets.zone, self._now(), targets.day_ends)
        return current if current == calendar or not await self._is_up(calendar) else calendar

    async def _is_up(self, calendar: date) -> bool:
        if calendar not in self._up:
            self._up[calendar] = bool(await self.store.all("SELECT id FROM sleep WHERE date = ? AND deleted_at IS NULL", (calendar.isoformat(),)))
        return self._up[calendar]

    async def day(self, text: str | None, exact: bool = False) -> date:
        """The day meant. At 1 am the calendar's date is still the evening before, unless it is `exact`:
        the day something is moved to."""
        current = await self.today()
        when = parse_day(text, current)
        return current if not exact and when > current and when == (await self.local_now()).date() else when

    async def filed(self, when: date) -> str:
        """After midnight, which day something went to: nobody can see it happen."""
        if when != await self.today() or when == (await self.local_now()).date():
            return ""
        return f" It counts for {when:%A}, {when:%b} {when.day}: the day ends at {(await self.targets()).day_ends} am."

    async def food_rows(self) -> list[dict[str, Any]]:
        if self._foods is None:
            await self._load()
        return self._foods

    async def food_objects(self) -> list[Food]:
        return [food_from_row(row) for row in await self.food_rows()]

    async def entries_between(self, start: date, end: date) -> list[dict[str, Any]]:
        return await self.store.all(*once.entries(start, end))

    async def totals_between(self, start: date, end: date) -> dict[date, DayTotal]:
        entries, days = await self.store.many([once.entries(start, end), once.days(start, end)])
        return analytics.day_totals(entries, days)

    async def morning_points(self) -> list[tuple[date, float]]:
        rows = await self.store.all(*once.MORNINGS)
        return analytics.morning_weights(rows)

    # --- logging food ---------------------------------------------------------

    async def log_food(self, items: list[dict[str, Any]], day: str | None = None, time: str | None = None) -> Reply:
        if not items:
            return Reply("Nothing to log: give at least one item.", error=True)
        when = await self.day(day)
        clock = sleep.clock_or(time) or ((await self.local_now()).strftime("%H:%M") if when == await self.today() else None)
        foods = await self.food_objects()
        statements, said, problems, logged = [], [], [], []
        for item in items:
            text = str(item.get("food") or "").strip()
            if not text:
                problems.append("an item had no food named")
                continue
            prepared = self._prepare_entry(text, item, foods)
            if isinstance(prepared, str):
                problems.append(prepared)
                continue
            statements.append(self._insert_entry(when, clock, prepared))
            said.append(prepared["said"])
            logged.append(prepared)
        if statements:
            await self.store.batch(statements)
        if not logged:
            return Reply("Nothing logged. " + " ".join(problems), {"problems": problems}, error=True)
        summary = await self._day_line(when)
        limits = await self._limit_line(when, logged)
        parts = ["Logged " + "; ".join(said) + "."]
        if problems:
            parts.append("Not logged: " + "; ".join(problems) + ".")
        parts.append(summary["text"])
        if when == await self.today() and analytics.behind_on_protein(summary["data"], await self.targets()):
            parts.append("Most of the day's calories are used and protein is behind, so make the rest lean: what_fits has ideas.")
        if limits:
            parts.append(limits)
        return Reply(
            " ".join(parts) + await self.filed(when),
            {
                "date": when.isoformat(),
                "logged": [{k: v for k, v in e.items() if k != "said"} for e in logged],
                "problems": problems,
                "day": summary["data"],
            },
        )

    def _prepare_entry(self, text: str, item: dict[str, Any], foods: list[Food]) -> dict[str, Any] | str:
        grams, ml_low, ml_high, count = quantities(text)
        if item.get("grams") is not None:
            grams = float(item["grams"])
        elif item.get("gross_grams") is not None:
            # Weighed on the plate with the bones, the bones weighed afterwards.
            grams = float(item["gross_grams"]) - float(item.get("bone_grams") or 0)
            if grams <= 0:
                return f"{text}: the bones weigh as much as the plate; check the two weights"
        if item.get("count") is not None:
            count = float(item["count"])
        if item.get("ml") is not None:
            ml_low = ml_high = float(item["ml"])
        name = split_top_level(text)[0]
        place = str(item.get("place") or "").strip().lower()
        # A dish from a restaurant the owner has saved: that restaurant's version first.
        here = [f for f in foods if place and f.place and (place in f.place.lower() or f.place.lower() in place)]

        def find(wanted: str) -> Food | None:
            return match_food(wanted, text, here) or match_food(wanted, text, foods)

        food = find(name)
        no_amount = grams is None and ml_low is None and count is None
        if no_amount:
            count = trailing_count(text)
        if said_first := leading_count(name):
            # "Two eggs": the amount comes first when it is said out loud.
            number, rest = said_first
            if known := find(rest):
                food, name = known, rest
                if no_amount and count is None:
                    count = number
        expected = None
        if food:
            probe = Entry(date.today(), 0, text, name, 0, grams=grams, ml_low=ml_low, ml_high=ml_high, count=count)
            expected = expected_for(probe, food)
        given = item.get("kcal")
        source = None
        if given is None:
            if expected is None:
                if food:
                    return f"{text}: {food.name} is in the food list but needs grams or a count; or estimate the calories"
                return f"{text}: not in the food list, so estimate the calories (round up) and log it again"
            kcal = round_up(expected[1])
            source = "label" if food.basis == "label" else "your estimate"
        else:
            kcal = round_up(float(given))
            if expected and kcal < expected[1] * UNDER_LABEL:
                kcal = round_up(expected[1])
                source = "raised to the label" if food.basis == "label" else "raised to your estimate"
        likely_low = likely_high = None
        if item.get("likely_kcal") is not None:
            likely_low = likely_high = int(round(float(item["likely_kcal"])))
        elif expected and source:
            likely_low, likely_high = int(round(expected[0])), int(round(expected[1]))
            if likely_low == kcal and likely_high == kcal:
                likely_low = likely_high = None
        macros = {}
        for macro in ("protein_g", "fat_g", "carbs_g", "fibre_g"):
            if item.get(macro) is not None:
                macros[macro] = float(item[macro])
            elif food and expected and getattr(food, macro) is not None and food.kcal_high:
                macros[macro] = round(getattr(food, macro) * expected[1] / food.kcal_high, 1)
        said = f"{text}: {kcal_text(kcal)}"
        if source:
            said += f" ({source})"
        if macros.get("protein_g"):
            said += f", {round(macros['protein_g'])} g protein"
        return {
            "name": name,
            "text": text,
            "kcal": kcal,
            "kcal_likely_low": likely_low,
            "kcal_likely_high": likely_high,
            "grams": grams,
            "ml_low": ml_low,
            "ml_high": ml_high,
            "count": count,
            "food_id": food.id if food else None,
            "food": food.name if food else None,
            "place": item.get("place"),
            "note": item.get("note"),
            **{m: macros.get(m) for m in ("protein_g", "fat_g", "carbs_g", "fibre_g")},
            "said": said,
        }

    @staticmethod
    def _insert_entry(when: date, clock: str | None, e: dict[str, Any]):
        return (
            "INSERT INTO entries (date, time, position, name, text, kcal, kcal_likely_low, kcal_likely_high, "
            "protein_g, fat_g, carbs_g, fibre_g, grams, ml_low, ml_high, count, food_id, place, note, source) "
            "VALUES (?, ?, (SELECT COALESCE(MAX(position), 0) + 1 FROM entries WHERE date = ?), "
            "?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'voice')",
            (
                when.isoformat(), clock, when.isoformat(), e["name"], e["text"], e["kcal"], e["kcal_likely_low"],
                e["kcal_likely_high"], e["protein_g"], e["fat_g"], e["carbs_g"], e["fibre_g"], e["grams"],
                e["ml_low"], e["ml_high"], e["count"], e["food_id"], e["place"], e["note"],
            ),
        )

    async def _day_line(self, when: date, totals: dict[date, DayTotal] | None = None) -> dict[str, Any]:
        targets = await self.targets()
        if totals is None:
            totals = await self.totals_between(when, when)
        total = totals.get(when, DayTotal(when))
        today = await self.today()
        target = targets.kcal_on(when)
        left = target - total.kcal if targets.chosen else None
        text = f"{day_name(when, today)}: {kcal_text(total.kcal)}"
        if left is None:
            text += " kcal."
        else:
            text += f" of {kcal_text(target)}, " + (f"{kcal_text(left)} left." if left >= 0 else f"{kcal_text(-left)} over.")
        if total.protein_g is not None:
            text += f" Protein {round(total.protein_g)} g"
            if targets.protein_low:
                text += f" of {round(targets.protein_low)}"
                if targets.protein_high and targets.protein_high != targets.protein_low:
                    text += f" to {round(targets.protein_high)}"
                if (short := round(targets.protein_low) - round(total.protein_g)) > 0:
                    text += f", {short} g to go"
            text += "."
        return {
            "text": text,
            "data": {
                "date": when.isoformat(),
                "kcal": total.kcal,
                "target": target if targets.chosen else None,
                "left": left,
                "likely_low": total.likely_low,
                "likely_high": total.likely_high,
                "protein_g": total.protein_g,
                "fat_g": total.fat_g,
                "carbs_g": total.carbs_g,
                "fibre_g": total.fibre_g,
                "entries": total.entries,
            },
        }

    async def _limit_line(self, when: date, logged: list[dict[str, Any]]) -> str:
        targets = await self.targets()
        if not targets.limits:
            return ""
        touched = [
            limit for limit in targets.limits
            if any(limit["word"].lower().rstrip("s") in e["text"].lower() for e in logged)
        ]
        if not touched:
            return ""
        start = week_start(when)
        entries = await self.entries_between(start, start + timedelta(days=6))
        lines = []
        for limit, used in analytics.limit_use(touched, entries):
            line = f"That is {used:g} of {limit['max']} {limit['unit']} of {limit['word']} this week"
            line += ", over the limit." if used > limit["max"] else "."
            lines.append(line)
        return " ".join(lines)

    # --- meals ---------------------------------------------------------------------

    async def save_meal(self, name: str, items: list[dict[str, Any]]) -> Reply:
        name = " ".join(name.split())
        if not name or not items:
            return Reply("A meal needs a name and at least one item.", error=True)
        await self.store.run(
            "INSERT INTO meals (name, items) VALUES (?, ?) ON CONFLICT (name) DO UPDATE SET items = excluded.items",
            (name, json.dumps(items)),
        )
        foods = "; ".join(str(item.get("food")) for item in items)
        return Reply(f'Saved {name}: {foods}. Say "log my {name}" to log it all at once.', {"name": name, "items": items})

    async def meals(self) -> list[dict[str, Any]]:
        return [
            {"name": row["name"], "items": json.loads(row["items"])}
            for row in await self.store.all(*once.MEALS)
        ]

    async def log_meal(self, name: str, day: str | None = None, time: str | None = None) -> Reply:
        meals = await self.meals()
        meal = next((m for m in meals if m["name"].lower() == name.strip().lower()), None)
        wanted = set(words(name)) - {"my", "usual", "meal"}
        if meal is None and wanted:
            scored = [(len(wanted & set(words(m["name"]))), m) for m in meals]
            scored = [pair for pair in scored if pair[0]]
            if scored:
                meal = max(scored, key=lambda pair: pair[0])[1]
        if meal is None:
            known = ", ".join(m["name"] for m in meals) or "none yet"
            return Reply(f"No saved meal called {name}. Saved meals: {known}.", {"meals": [m["name"] for m in meals]}, error=True)
        reply = await self.log_food(meal["items"], day, time)
        reply.text = f"{meal['name']}: {reply.text}"
        reply.data["meal"] = meal["name"]
        return reply

    # --- reading the day --------------------------------------------------------

    async def day_summary(self, day: str | None = None, detail: bool = False) -> Reply:
        when = await self.day(day)
        targets = await self.targets()
        entries, day_rows, workouts, weights, nights, sets, said = await self.store.many([
            once.entries(when, when),
            once.days(when, when),
            *(
                (f"SELECT * FROM {table} WHERE date = ? AND deleted_at IS NULL ORDER BY id", (when.isoformat(),))
                for table in ("workouts", "weigh_ins", "sleep", "lifts", "events")
            ),
        ])

        def number(letter: str, row: dict[str, Any]) -> str:
            return f"[#{letter}{row['id']}] " if detail else ""

        line = await self._day_line(when, analytics.day_totals(entries, day_rows))
        parts = [line["text"]]
        data = line["data"]
        if data["fat_g"] is not None or data["fibre_g"] is not None:
            parts.append(
                f"Fat {grams_text(data['fat_g'])} g, carbs {grams_text(data['carbs_g'])} g, fibre {grams_text(data['fibre_g'])} g."
            )
        if data["likely_low"] != data["kcal"] or data["likely_high"] != data["kcal"]:
            parts.append(f"Likely {kcal_text(data['likely_low'])} to {kcal_text(data['likely_high'])}.")
        if weights:
            parts.append("Weighed " + ", ".join(f"{number('w', w)}{targets.weight(w['lb'])} ({w['kind']})" for w in weights) + ".")
        if nights:
            parts.append("Slept " + "; ".join(number("s", n) + sleep.night_text(n) for n in nights) + ".")
        if workouts:
            parts.append("Exercise: " + "; ".join(
                number("x", w) + w["summary"] + (f", {length}" if (length := sessions.length_text(w)) else "") for w in workouts
            ) + " (not eaten back).")
        if detail and sets:
            parts.append("Sets: " + "; ".join(
                number("g", s) + lifts.row_line(s, targets.unit) for s in sets
            ) + ".")
        if detail and said:
            parts.append("Notes: " + "; ".join(f"{number('n', n)}{notes.start_of(n)}" for n in said) + ".")
        if detail and entries:
            parts.append("Items: " + "; ".join(f"[#{e['id']}] {e['text']}: {e['kcal']}" for e in entries) + ".")
        elif entries:
            parts.append(f"{len(entries)} items.")
        else:
            parts.append("Nothing logged yet.")
        data["items"] = [
            {k: e.get(k) for k in ("id", "time", "text", "kcal", "kcal_likely_low", "kcal_likely_high", "protein_g", "source")}
            for e in entries
        ]
        data["workouts"] = [w["summary"] for w in workouts]
        data["weigh_ins"] = [{"id": w["id"], "lb": w["lb"], "kind": w["kind"]} for w in weights]
        return Reply(" ".join(parts), data)

    async def friend_message(self, day: str | None = None) -> Reply:
        when = await self.day(day)
        targets = await self.targets()
        total = (await self.totals_between(when, when)).get(when, DayTotal(when))
        values = [kcal_text(total.kcal), grams_text(total.protein_g), grams_text(total.fat_g), grams_text(total.carbs_g), grams_text(total.fibre_g)]
        message = targets.friend_format
        for value in values:
            message = message.replace("X", value, 1)
        entries = await self.entries_between(when, when)
        foods = [e["text"] for e in entries]
        text = message
        if foods:
            text += " Eaten: " + "; ".join(foods) + "."
        return Reply(text, {"message": message, "foods": foods, "date": when.isoformat()})

    # --- the evening nudge ------------------------------------------------------

    async def nudge_due(self) -> bool:
        """True in the owner's nudge hour (9 pm unless the setting says otherwise)."""
        settings = await self.settings()
        try:
            hour = int(settings.get("nudge_hour") or 21)
        except ValueError:
            hour = 21
        return (await self.local_now()).hour == hour

    async def evening_note(self) -> Reply:
        today = await self.today()
        targets = await self.targets()
        line = await self._day_line(today)
        data = line["data"]
        if not data["entries"]:
            return Reply("Nothing logged today. Say what you ate and it's done.", data)
        text = line["text"]
        if "friend" not in targets.extras:
            return Reply(text, data)
        message = (await self.friend_message()).data["message"]
        return Reply(f"{text} For your friend: {message}", {**data, "friend_message": message})

    # --- the food list ----------------------------------------------------------

    async def find_food(self, query: str, grams: float | None = None, count: float | None = None, ml: float | None = None) -> Reply:
        foods = await self.food_objects()
        wanted = set(words(query))
        scored = []
        for food in foods:
            have = set(words(food.name))
            overlap = len(wanted & have)
            if overlap:
                scored.append((overlap / len(wanted | have) + (0.001 if food.basis == "label" else 0), food))
        best = match_food(split_top_level(query)[0], query, foods)
        ranked = [food for _, food in sorted(scored, key=lambda pair: -pair[0])]
        if best:
            ranked = [best] + [f for f in ranked if f.id != best.id]
        if not ranked:
            return Reply(
                f"{query} is not in the food list. Estimate it (round up), and if there is a label, save it with save_food.",
                {"found": []},
            )
        lines, found = [], []
        for food in ranked[:3]:
            line = describe_food(food)
            amount = None
            if grams is not None or count is not None or ml is not None:
                probe = Entry(date.today(), 0, query, query, 0, grams=grams, ml_low=ml, ml_high=ml, count=count)
                expected = expected_for(probe, food)
                if expected:
                    amount = round_up(expected[1])
                    asked = f"{grams:g} g" if grams is not None else f"{ml:g} ml" if ml is not None else f"{count:g}"
                    line += f" {asked} comes to {kcal_text(amount)}"
                    if food.protein_g is not None and food.kcal_high:
                        line += f", {round(food.protein_g * expected[1] / food.kcal_high)} g protein"
                    line += "."
            lines.append(line)
            found.append({"id": food.id, "name": food.name, "basis": food.basis, "kcal_for_amount": amount})
        return Reply(" ".join(lines), {"found": found})

    async def save_food(
        self,
        name: str,
        kcal: float,
        amount: float,
        unit: str,
        protein_g: float | None = None,
        fat_g: float | None = None,
        carbs_g: float | None = None,
        fibre_g: float | None = None,
        basis: str = "label",
        pieces_in_amount: float | None = None,
        grams_in_amount: float | None = None,
        notes: str | None = None,
        place: str | None = None,
    ) -> Reply:
        unit = {"gram": "g", "grams": "g", "millilitre": "ml", "milliliter": "ml", "pieces": "piece"}.get(unit, unit)
        if unit not in ("g", "ml", "piece"):
            return Reply("unit must be g, ml or piece", error=True)
        if basis not in ("label", "estimate"):
            basis = "label"
        amount_grams = amount if unit == "g" else grams_in_amount
        pieces = amount if unit == "piece" else pieces_in_amount
        piece_kcal = kcal / pieces if pieces else None
        salty = 1 if notes and "salty" in notes.lower() else 0
        await self.store.run(
            "INSERT INTO foods (name, basis, kcal_low, kcal_high, amount, unit, amount_grams, pieces, piece_kcal_low, "
            "piece_kcal_high, protein_g, fat_g, carbs_g, fibre_g, salty, place, notes, source) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'voice') "
            "ON CONFLICT (source, name) DO UPDATE SET basis = excluded.basis, kcal_low = excluded.kcal_low, "
            "kcal_high = excluded.kcal_high, amount = excluded.amount, unit = excluded.unit, "
            "amount_grams = excluded.amount_grams, pieces = excluded.pieces, piece_kcal_low = excluded.piece_kcal_low, "
            "piece_kcal_high = excluded.piece_kcal_high, protein_g = excluded.protein_g, fat_g = excluded.fat_g, "
            "carbs_g = excluded.carbs_g, fibre_g = excluded.fibre_g, salty = excluded.salty, place = excluded.place, "
            "notes = excluded.notes",
            (
                name.strip(), basis, kcal, kcal, amount, unit, amount_grams, pieces, piece_kcal, piece_kcal,
                protein_g, fat_g, carbs_g, fibre_g, salty, place, notes,
            ),
        )
        self._foods = None
        food = Food(0, name.strip(), basis, "", kcal_low=kcal, kcal_high=kcal, amount=amount, unit=unit,
                    amount_grams=amount_grams, pieces=pieces, piece_kcal_low=piece_kcal, piece_kcal_high=piece_kcal,
                    protein_g=protein_g, place=place)
        return Reply("Saved. " + describe_food(food), {"name": name.strip()})

    # --- weight, exercise, events -----------------------------------------------

    def stamp(self) -> str:
        return self._now().strftime("%Y-%m-%dT%H:%M:%SZ")

    async def log_weight(self, weight: float, unit: str | None = None, kind: str | None = None, day: str | None = None,
                         time: str | None = None, note: str | None = None) -> Reply:
        targets = await self.targets()
        unit = unit or targets.unit
        lb = body_pounds(weight, unit)
        if lb is None:
            return Reply(f"{weight:g} {unit} doesn't look like a body weight; nothing logged.", error=True)
        when = await self.day(day)
        mornings = "SELECT * FROM weigh_ins WHERE date = ? AND kind = 'morning' AND deleted_at IS NULL ORDER BY id LIMIT 1"
        earlier = await one(self.store, mornings, (when.isoformat(),))
        now = await self.local_now()
        if earlier and kind == "morning" and when == await self.today() != now.date() and now.hour >= targets.day_ends - 1:
            # Up before the day was due to end, and weighed: that is the new day's morning, not another of the last one's.
            when, earlier = now.date(), await one(self.store, mornings, (now.date().isoformat(),))
        clock = sleep.clock_or(time) or (now.strftime("%H:%M") if when in (await self.today(), now.date()) else None)
        asked = kind
        if kind not in ("morning", "daytime", "other"):
            kind = "other" if earlier else "morning"
        # One morning weigh-in a day: a second one, said to be the morning's, is a correction.
        statements = [drop_mornings(when, self.stamp())] if kind == "morning" and earlier else []
        statements.append((
            "INSERT INTO weigh_ins (date, time, lb, kind, note, source) VALUES (?, ?, ?, ?, ?, 'voice')",
            (when.isoformat(), clock, round(lb, 1), kind, note),
        ))
        await self.store.batch(statements)
        new = await one(self.store, "SELECT id FROM weigh_ins WHERE date = ? AND deleted_at IS NULL ORDER BY id DESC LIMIT 1", (when.isoformat(),))
        new_id = new["id"] if new else None
        points = await self.morning_points()
        text = f"Logged {targets.weight(lb)}" + (f" ({lb / analytics.LB_PER_KG:.1f} kg)" if targets.unit == "lb" else "") + f", {kind}."
        if len(statements) > 1:
            text += f" It replaces the {targets.weight(earlier['lb'])} from that morning."
        elif kind != "morning" and earlier and asked is None:
            text += (
                f" The {targets.weight(earlier['lb'])} from that morning still counts for the trend. If this one should "
                "replace it, log it again with kind 'morning'."
            )
        elif kind != "morning":
            text += " Only morning weigh-ins count toward the trend."
        week = analytics.average_between(points, when - timedelta(days=6), when)
        before = analytics.average_between(points, when - timedelta(days=13), when - timedelta(days=7))
        if week[0] is not None and week[1] >= 2:
            text += f" 7-day average {targets.weight_number(week[0])} over {week[1]} mornings"
            if before[0] is not None:
                change = week[0] - before[0]
                text += f", {'down' if change < 0 else 'up'} {targets.weight_number(abs(change))} from the week before"
            text += "."
        text += " Judge it by the weekly average, not one morning." + await self.filed(when)
        return Reply(text, {"id": new_id, "lb": round(lb, 1), "kind": kind, "date": when.isoformat()})

    async def log_workout(self, summary: str, kcal_estimate: int | None = None, details: str | None = None,
                          day: str | None = None, start: str | None = None, end: str | None = None,
                          minutes: float | None = None) -> Reply:
        """A gym session joins the one the day already has: there is one a day."""
        when = await self.day(day)
        summary = lifts.gym_summary(summary)
        unit, gym, twice = (await self.targets()).unit, None, None

        def told(there: dict[str, Any] | None, sets: list[dict[str, Any]]) -> dict[str, Any]:
            """The session there is, or a new one, with what is said now."""
            nonlocal gym
            gym = there
            workout = dict(sessions.times_said(there or {"date": when.isoformat(), "summary": summary, "said": ""}, start, end, minutes))
            workout["kcal_estimate"] = kcal_estimate if kcal_estimate is not None else workout.get("kcal_estimate")
            name, line = sessions.joined(sessions.said(there, sets) if there else "", summary)
            lines = [workout.get("details"), line, details.strip() if details and details.strip() not in (workout.get("details") or "") else None]
            workout["said"], workout["details"] = name, "\n".join(part for part in lines if part) or None
            return sessions.rewritten(workout, sessions.kept(sets), sets, unit)

        try:
            if lifts.gym_parts(summary):
                read = await sessions.on(self.store, when.isoformat())
                workout = await sessions.write(self.store, when.isoformat(), told, read)
            else:
                workout = {"date": when.isoformat(), "summary": summary, "kcal_estimate": kcal_estimate, "details": details}
                workout = dict(sessions.times_said(workout, start, end, minutes))
                twice = await one(
                    self.store, "SELECT id FROM workouts WHERE date = ? AND summary = ? AND deleted_at IS NULL", (when.isoformat(), summary)
                )
                workout["id"] = await self.store.run(*sessions.save(workout))
        except ValueError as error:
            return Reply(f"Nothing logged: {error}.", error=True)
        text = f"Added to the gym session already logged that day: {workout['summary']}" if gym else f"Logged {workout['summary']}"
        if length := sessions.length_text(workout):
            text += f", {length}"
        if workout["kcal_estimate"]:
            text += f", about {workout['kcal_estimate']} kcal"
        text += ". Not eaten back: the food target stays the same."
        if twice:
            text += " The same one was already logged that day; if it is the same, take this one out with remove_entry 'last workout'."
        return Reply(text + await self.filed(when), {"id": workout["id"], "date": when.isoformat(), "joined": bool(gym)})

    async def log_event(self, text: str, day: str | None = None, about: str | None = None) -> Reply:
        when = await self.day(day)
        kind = about if about in notes.KINDS else notes.kind_of({"text": text})
        text = notes.as_kind(text, kind)
        new_id = await self.store.run(
            "INSERT INTO events (date, text, section, kind, source) VALUES (?, ?, 'voice', ?, 'voice')", (when.isoformat(), text, kind)
        )
        return Reply(
            f"Noted for {short_day(when)}: {text.rstrip('.')}. It will show {notes.KINDS[kind]}." + await self.filed(when),
            {"id": new_id, "kind": kind},
        )

    async def log_sleep(self, asleep: str | None = None, awake: str | None = None, hours: float | None = None,
                        feel: float | None = None, day: str | None = None, note: str | None = None) -> Reply:
        """One night per day: saying more about it, or something else, changes the same night."""
        when, now = await self.day(day), await self.local_now()
        nights = "SELECT * FROM sleep WHERE date = ? AND deleted_at IS NULL ORDER BY id DESC LIMIT 1"
        before = await one(self.store, nights, (when.isoformat(),))
        if when == await self.today() != now.date():
            # Up before the day was due to end: this is the night that ends it, whatever date comes with it. A time for waking up
            # that is still to come was this morning's, and without one a second night can only be the new one.
            if sleep.is_past(awake, now) if awake else before and hours is not None and now.hour >= (await self.targets()).day_ends - 1:
                when, before = now.date(), await one(self.store, nights, (now.date().isoformat(),))
        try:
            night = sleep.merge(before, {"asleep": asleep, "awake": awake, "hours": hours, "feel": feel, "note": note})
        except ValueError as error:
            return Reply(f"Nothing logged: {error}.", error=True)
        values = tuple(night[key] for key in ("asleep", "awake", "hours", "feel", "note"))
        if before:
            await self.store.run("UPDATE sleep SET asleep = ?, awake = ?, hours = ?, feel = ?, note = ? WHERE id = ?", (*values, before["id"]))
        else:
            await self.store.run(
                "INSERT INTO sleep (asleep, awake, hours, feel, note, date, source) VALUES (?, ?, ?, ?, ?, ?, 'voice')",
                (*values, when.isoformat()),
            )
        self._up.clear()
        today = await self.today()
        whose = "last night" if when == today else f"the night before {day_name(when, today)}"
        text = f"{'Changed' if before else 'Logged'} {whose}: {sleep.night_text(night)}."
        week = await self.nights(when - timedelta(days=6), when)
        if len(week) >= 2:
            text += f" Averaging {sleep.hours_text(sum(n['hours'] for n in week) / len(week))} over the last {len(week)} nights logged."
        return Reply(text, {"date": when.isoformat(), **night})

    async def nights(self, start: date, end: date) -> list[dict[str, Any]]:
        return await self.store.all(
            "SELECT * FROM sleep WHERE date BETWEEN ? AND ? AND deleted_at IS NULL ORDER BY date", (start.isoformat(), end.isoformat())
        )

    async def waists(self) -> list[dict[str, Any]]:
        return await self.store.all(*once.WAIST)

    # --- lifts ---------------------------------------------------------------------------

    async def lift_goals(self) -> dict[str, float]:
        try:
            return {lifts.exercise_name(k): float(v) for k, v in json.loads((await self.settings()).get("lift_goals") or "{}").items()}
        except (ValueError, AttributeError):
            return {}

    async def profiles(self) -> dict[str, dict[str, Any]]:
        """What each exercise is done on and what is planned for it, by name."""
        return {row["name"]: row for row in await self.store.all(*once.EXERCISES)}

    async def log_lifts(self, items: list[dict[str, Any]], day: str | None = None, again: bool = False) -> Reply:
        """`again`: the same sets really were done twice that day, so they are not a repeat of what is logged."""
        when = await self.day(day)
        targets = await self.targets()
        names = [lifts.exercise_name(str(item.get("exercise") or "")) for item in items]
        if not items or not all(names):
            return Reply("Each lift needs an exercise, reps and a weight.", error=True)
        await once.warm(self.store, [once.SETS, once.EXERCISES, *sessions.queries(when.isoformat())])
        known = await machines.names(self)
        names = [machines.known_name(name, known) for name in names]
        profiles = await self.profiles()
        history = await self.store.all(*once.SETS)
        top = {name: lifts.best_set(name, [s for row in history if row["exercise"] == name for s in lifts.counted(row)]) for name in names}
        goals = await self.lift_goals()
        new, how = [], {}
        for item, name in zip(items, names):
            sets, plates = machines.sets_from(item, name, targets.unit, profiles.get(name))
            row = {"date": when.isoformat(), "exercise": name, **lifts.as_row(name, sets), "note": item.get("note")}
            new.append(row)
            if plates:
                how[id(row)] = plates
        read = await sessions.on(self.store, when.isoformat())
        before = sessions.kept(read[1])
        repeated = [] if again else sessions.repeated(new, before)
        new = [row for row in new if not any(row is other for other in repeated)]
        alike = [] if again else sessions.look_alike(new, before)
        twice = "; ".join(lifts.row_line(row, targets.unit) for row in repeated)
        if repeated and not new:
            return Reply(
                f"Already logged that day, so not saved twice: {twice}. If they did it a second time, log it with again true."
                + await self.filed(when), {"date": when.isoformat(), "lifts": [], "repeated": len(repeated)},
            )
        statements, said, lines = [], [], []
        for row in new:
            name, done = row["exercise"], lifts.counted(row)
            statements.append((
                "INSERT INTO lifts (date, exercise, sets, reps, weight_lb, set_list, note, source) VALUES (?, ?, ?, ?, ?, ?, ?, 'voice')",
                (when.isoformat(), name, row["sets"], row["reps"], row["weight_lb"], row["set_list"], row["note"]),
            ))
            text = lifts.row_line(row, targets.unit)
            lines.append(text)
            if id(row) in how:
                text += f" ({how[id(row)]})"
            if done:
                best, was = lifts.best_set(name, done), top[name]
                if estimate := lifts.set_max(name, best["lb"], best["reps"]):
                    text += f", estimated max {targets.whole(estimate)}"
                better = not was or lifts.strength(name, best["lb"], best["reps"]) > lifts.strength(name, was["lb"], was["reps"])
                if was and better:
                    old = lifts.set_max(name, was["lb"], was["reps"])
                    text += f", a new best (was {targets.whole(old) if old else lifts.describe_set(name, was['lb'], was['reps'], targets.unit)})"
                if better:
                    top[name] = was = best
                if name in goals and (reached := lifts.set_max(name, was["lb"], was["reps"])):
                    gap = goals[name] - reached
                    goal = targets.load(goals[name]).split()[0]
                    text += f"; {targets.whole(gap)} {targets.unit} from {goal}" if gap > 0 else f"; past the {goal} goal"
                planned = (profiles.get(name) or {}).get("next_lb")
                if planned and machines.is_done(name, planned, done) and not machines.planned_since(profiles[name], name, before, when, targets):
                    text += f", the {targets.load(planned)} that was planned"
                    statements.append((
                        "UPDATE exercises SET next_lb = NULL, next_sets = NULL, next_reps = NULL, next_note = NULL, updated_at = ? WHERE name = ?",
                        (self.stamp(), name),
                    ))
                    profiles[name] = {**profiles[name], "next_lb": None}
            said.append(text)
        clock = (await self.local_now()).strftime("%H:%M") if when == await self.today() else None
        pending = list(new)  # not in the table yet, the first time

        def lifted(there: dict[str, Any] | None, sets: list[dict[str, Any]]) -> dict[str, Any]:
            workout = there or {"date": when.isoformat(), "summary": "Gym", "said": ""}
            if clock:
                workout = sessions.times_logged(workout, clock, len(before))
            every = sets + pending
            pending.clear()
            return sessions.rewritten(workout, sessions.kept(every), every, targets.unit)

        workout = await sessions.write(self.store, when.isoformat(), lifted, read, statements)
        text = "Logged " + "; ".join(said) + ". " + lifts.sorted_under([row["exercise"] for row in new])
        if alike:
            text += " All of these were logged before that day. If it is the same list again and not another round, take them out with remove_entry."
        if repeated:
            text += f" Already logged that day, so not saved twice: {twice}. If they did it a second time, log it with again true."
        return Reply(text + await self.filed(when), {
            "date": when.isoformat(), "lifts": lines, "session": workout["summary"], "repeated": len(repeated),
        })

    async def split(self) -> list[str]:
        """The gym days in the order the owner trains them, in their own words; empty when there is none."""
        try:
            return [str(day) for day in json.loads((await self.settings()).get("split") or "[]")]
        except ValueError:
            return []

    async def rotation(self) -> dict[str, Any] | None:
        """Which day of the split is next, after every session there was."""
        split = await self.split()
        if not split:
            return None
        workouts, sets = await self.store.many([once.SESSIONS, once.SETS])
        by_day: dict[str, list[dict[str, Any]]] = {}
        for row in sets:
            by_day.setdefault(row["date"], []).append(row)
        done = []
        for workout in (w for w in workouts if lifts.gym_parts(w["summary"])):
            own = by_day.get(workout["date"], [])
            done.append((workout["created_at"], workout["date"], rotation.trained(sessions.said(workout, own), own)))
        current = rotation.following(split, [session[1:] for session in done])
        # What the owner said is next counts until they train.
        if chosen := json.loads((await self.settings()).get("split_next") or "{}"):
            since = rotation.following(split, [session[1:] for session in done if session[0] > chosen["at"] and session[1] >= chosen.get("day", "")], chosen["step"])
            current = {**since, "dates": current["dates"], "last": current["dates"][since["step"] - 1]}
        return current

    async def gym(self) -> dict[str, Any]:
        """Every lift by part of the body, when each was last trained, the latest sessions, the plan, and the notes about training."""
        today = await self.today()
        sets, workouts, events, exercises, _ = await self.store.many([once.SETS, once.workouts(today), once.NOTES, once.EXERCISES, once.SESSIONS])
        targets = await self.targets()
        profiles = {row["name"]: row for row in exercises}
        training_events = [
            {"date": event["date"], "text": event["text"]} for event in reversed(events)
            if event["date"] >= once.since(today) and notes.kind_of(event) == "training"
        ]
        planned = tuple(row["name"] for row in exercises if row["next_lb"] is not None or row["next_reps"])
        gym = lifts.build(sets, await self.lift_goals(), workouts, lifts.training_notes(training_events), targets.unit, planned)
        for lift in gym["lifts"]:
            profile = profiles.get(lift["name"])
            lift["machine"] = {key: profile[key] for key in machines.FIELDS} if profile else None
            lift["machine_text"], lift["next_text"] = machines.machine_text(profile, targets), machines.next_text(profile, targets)
        latest = [w for w in reversed(workouts) if lifts.gym_parts(w["summary"])][:8]
        training = lifts.training_week(workouts, sets, gym["last"], today, targets.gym_days)
        if current := await self.rotation():
            training["next"] = current
        elif training["next"]:
            training["next"]["groups"] = [training["next"]["day"]]
        settings = await self.settings()
        return {
            **gym,
            "training": training,
            "plan": {"text": settings.get("training_plan"), "split": await self.split()},
            "sessions": [
                {
                    **{key: w[key] for key in ("id", "date", "summary", "started", "ended", "minutes", "timing")},
                    "sets": [{"exercise": s["exercise"], "runs": lifts.runs(s)} for s in sets if s["date"] == w["date"]],
                    # The lifts that were better than ever before on that day.
                    "bests": [x["name"] for x in gym["lifts"] if w["date"] in x.get("best_dates", [])],
                }
                for w in latest
            ],
        }

    async def lift_progress(self, exercise: str | None = None, day: str | None = None) -> Reply:
        gym = await self.gym()
        targets = await self.targets()
        today = await self.today()
        found = gym["lifts"]
        training, standing_plan, opening = gym["training"], gym["plan"], ""
        if day == "next" and not exercise:
            following = training["next"]
            if not following:
                return Reply("No push, pull or leg day logged yet, so start with any of them.", {"training": training})
            day = following.get("name") or following["day"]
            opening = f"Next up is {day}" + (f", day {following['step']} of {following['of']} of the split" if standing_plan["split"] else "")
            opening += f", last done {days_ago(following['last'], today)}" if following["last"] else ", not done yet"
            opening += f". This week: {training['weeks'][0]['gym_days']} of {training['goal']} gym days. "
        if exercise:
            wanted = machines.known_name(lifts.exercise_name(exercise), [x["name"] for x in found])
            kind = lifts.classify(wanted)
            found = [x for x in found if x["name"] == wanted] or [
                x for x in found if kind and (other := lifts.classify(x["name"])) and other.name == kind.name
            ]
        elif day:
            # 'push' is a group; 'chest and back' and 'arms' are muscles out of several.
            found = [x for x in found if x["day"] == day] if day in lifts.DAYS else [x for x in found if rotation.trains(day, x["name"])]
        standing = f" The owner's training plan: {standing_plan['text']}" if standing_plan["text"] and not exercise else ""
        if opening and not found:
            return Reply(opening + "No exercises logged for it yet." + standing, {"lifts": {}, "training": training, "plan": standing_plan})
        if not found or (exercise and not any(x["status"] in ("logged", "planned") for x in found)):
            known = ", ".join(sorted(x["name"] for x in gym["lifts"] if x["status"] == "logged")) or "none yet"
            asked = f" for {lifts.exercise_name(exercise)}" if exercise else f" for {day} day" if day else ""
            return Reply(f"No sets logged{asked}. Lifts so far: {known}.", {"lifts": {}, "notes": gym["notes"]})
        parts, heading = [], None
        for lift in found:
            if not exercise and lift["day"] != heading:
                heading = lift["day"]
                last = gym["last"].get(heading)
                parts.append(f"{heading.capitalize()}, biggest first" + (f" (last on {short_day(last)})." if last else "."))
            parts.append(f"{lift['name']}: {self._lift_line(lift, targets)}.")
        if not exercise and gym["notes"]:
            parts.append(f"The owner's training note from {short_day(gym['notes'][0]['date'])}: {gym['notes'][0]['text']}")
        return Reply(opening + " ".join(parts) + standing, {
            "lifts": {x["name"]: x for x in found}, "last": gym["last"], "notes": gym["notes"], "training": training, "plan": standing_plan,
        })

    @staticmethod
    def _lift_line(lift: dict[str, Any], targets: Targets) -> str:
        """One lift as it is said: the best set, how it moved, the goal, the machine, and the weight for next time."""
        text = {
            "planned": "in the plan, no sets yet",
            "goal": f"no sets yet, goal {targets.load(lift['goal']).split()[0]}" if lift["goal"] else "",
            "in words": f"done on {short_day(lift['last_date'])}, not saved as sets" if lift.get("last_date") else "",
            "warmed up": "only warm-ups so far",
        }.get(lift["status"])
        if text is None:
            text = f"best {lift['best_text']} on {short_day(lift['best_date'])}"
            if lift["estimated_max"]:
                text += f", estimated max {targets.whole(lift['estimated_max'])}"
            if lift["change"] is not None:
                moved = f"{'up' if lift['change'] > 0 else 'down'} {targets.whole(abs(lift['change']))} since"
                text += f", {moved if abs(lift['change']) >= 0.5 else 'the same as'} the first session"
            if lift["goal"] and lift["estimated_max"]:
                gap = lift["goal"] - lift["estimated_max"]
                goal = targets.load(lift["goal"]).split()[0]
                text += f"; {targets.whole(gap)} {targets.unit} to the {goal} goal" if gap > 0 else f"; the {goal} goal is reached"
        if lift.get("machine_text"):
            text += f"; {lift['machine_text']}"
        if lift.get("next_text"):
            text += f"; next time {lift['next_text']}"
        return text

    # --- fixing mistakes -----------------------------------------------------------

    async def _entry(self, entry_id: Any) -> dict[str, Any] | None:
        if str(entry_id).lower() in ("last", "latest", "previous"):
            return await one(self.store, "SELECT * FROM entries WHERE deleted_at IS NULL ORDER BY created_at DESC, id DESC LIMIT 1")
        try:
            number = int(str(entry_id).lstrip("#"))
        except ValueError:
            return None
        return await one(self.store, "SELECT * FROM entries WHERE id = ? AND deleted_at IS NULL", (number,))

    async def remove_entry(self, entry_id: Any) -> Reply:
        entry = await self._entry(entry_id)
        if not entry:
            return Reply(f"No entry {entry_id}. Ask for the day's items with detail to see the numbers.", error=True)
        await self.store.run("UPDATE entries SET deleted_at = ? WHERE id = ?", (self.stamp(), entry["id"]))
        line = await self._day_line(date.fromisoformat(entry["date"]))
        return Reply(f"Removed {entry['text']} ({entry['kcal']}). {line['text']}", {"id": entry["id"], "day": line["data"]})

    async def fix_entry(self, entry_id: Any, food: str | None = None, kcal: float | None = None, grams: float | None = None,
                        count: float | None = None, likely_kcal: float | None = None, protein_g: float | None = None,
                        fat_g: float | None = None, carbs_g: float | None = None, fibre_g: float | None = None,
                        day: str | None = None) -> Reply:
        entry = await self._entry(entry_id)
        if not entry:
            return Reply(f"No entry {entry_id}. Ask for the day's items with detail to see the numbers.", error=True)
        item = {
            "food": food or entry["text"],
            "kcal": kcal if kcal is not None else (None if (grams is not None or count is not None or food) else entry["kcal"]),
            "grams": grams,
            "count": count,
            "likely_kcal": likely_kcal,
            "protein_g": protein_g if protein_g is not None else entry.get("protein_g"),
            "fat_g": fat_g if fat_g is not None else entry.get("fat_g"),
            "carbs_g": carbs_g if carbs_g is not None else entry.get("carbs_g"),
            "fibre_g": fibre_g if fibre_g is not None else entry.get("fibre_g"),
            "place": entry.get("place"),
            "note": entry.get("note"),
        }
        prepared = self._prepare_entry(item["food"], item, await self.food_objects())
        if isinstance(prepared, str):
            return Reply("Not changed: " + prepared, error=True)
        when = (await self.day(day, exact=True)) if day else date.fromisoformat(entry["date"])
        await self.store.run(
            "UPDATE entries SET date = ?, name = ?, text = ?, kcal = ?, kcal_likely_low = ?, kcal_likely_high = ?, "
            "protein_g = ?, fat_g = ?, carbs_g = ?, fibre_g = ?, grams = ?, ml_low = ?, ml_high = ?, count = ?, "
            "food_id = ? WHERE id = ?",
            (
                when.isoformat(), prepared["name"], prepared["text"], prepared["kcal"], prepared["kcal_likely_low"],
                prepared["kcal_likely_high"], prepared["protein_g"], prepared["fat_g"], prepared["carbs_g"],
                prepared["fibre_g"], prepared["grams"], prepared["ml_low"], prepared["ml_high"], prepared["count"],
                prepared["food_id"], entry["id"],
            ),
        )
        line = await self._day_line(when)
        return Reply(f"Changed to {prepared['said']}. {line['text']}", {"id": entry["id"], "day": line["data"]})

    # --- looking back ------------------------------------------------------------------

    async def weekly_review(self, day: str | None = None) -> Reply:
        today = await self.today()
        when = await self.day(day)
        start = week_start(when)
        targets = await self.targets()
        first, last = start - timedelta(days=21), start + timedelta(days=6)
        await once.warm(self.store, [once.entries(first, last), once.days(first, last), once.MORNINGS])
        totals = await self.totals_between(first, last)
        points = await self.morning_points()
        workouts = await self.store.all("SELECT * FROM workouts WHERE date BETWEEN ? AND ? AND deleted_at IS NULL",
                                        (start.isoformat(), (start + timedelta(days=6)).isoformat()))
        events = await self.store.all("SELECT * FROM events WHERE date BETWEEN ? AND ? AND deleted_at IS NULL",
                                      (start.isoformat(), (start + timedelta(days=6)).isoformat()))
        events = [e for e in events if notes.kind_of(e) == "body"]
        week = analytics.week_review(when, today, totals, points, workouts, events, targets)
        text, data = speak_week(week, targets), week_data(week)
        if targets.phases and when == today and (standing := await phases.plan_text(self)):
            text += f" {standing}"
        if nights := await self.nights(start, start + timedelta(days=6)):
            average = sum(n["hours"] for n in nights) / len(nights)
            text += f" Slept {sleep.hours_text(average)} a night over {len(nights)} night{'s' if len(nights) != 1 else ''}"
            felt = [n["feel"] for n in nights if n["feel"]]
            text += f", felt {sum(felt) / len(felt):.1f} of 5." if felt else "."
            data["sleep_hours"] = round(average, 2)
        return Reply(text, data)

    async def progress(self) -> Reply:
        today = await self.today()
        targets = await self.targets()
        first = today - timedelta(days=once.WINDOW - 1)
        await once.warm(self.store, [once.entries(first, today), once.days(first, today), once.MORNINGS])
        points = await self.morning_points()
        totals = await self.totals_between(first, today)
        trend = analytics.ema_trend(points)
        rolling = analytics.rolling_average(points)
        slope = analytics.slope_lb_per_week(points, today)
        # The cut there is, or was last: each one starts with a week of water.
        cut = next((phase for phase in reversed(targets.phases) if phase["kind"] == phases.CUT and phase.get("started")), None)
        burn = analytics.maintenance(totals, points, today - timedelta(days=1), date.fromisoformat(cut["started"]) if cut else None)
        outlook = await self.outlook(points)
        parts = []
        if not points:
            parts.append("No morning weigh-ins yet.")
        else:
            parts.append(f"Last morning weigh-in {targets.weight(points[-1][1])} on {points[-1][0]:%b} {points[-1][0].day}.")
            parts.append(f"7-day average {targets.weight_number(rolling[-1][1])}, smoothed trend {targets.weight_number(trend[-1][1])}.")
        if slope is not None:
            parts.append(f"Changing {targets.weight(abs(slope))} a week {'down' if slope < 0 else 'up'}.")
        else:
            parts.append("Too few weigh-ins yet for a rate: it needs 5 mornings across a week.")
        for at, goal in enumerate(outlook["goals"]):
            kg = goal["lb"] / analytics.LB_PER_KG
            weight = f"{kg:.1f} kg" if targets.unit == "kg" else f"{goal['lb']:.0f} lb ({kg:.0f} kg)"
            name = "Goal" if at == 0 else "Then"
            when = f", around {phases.long_day(goal['date'], today)} at this rate" if goal["date"] else ", reached" if goal["reached"] else ""
            parts.append(f"{name} {weight}{when}.")
        parts.append(maintenance_text(burn))
        data = {
            "points": [(d.isoformat(), lb) for d, lb in points],
            "trend": [(d.isoformat(), round(lb, 2)) for d, lb in trend],
            "rolling": [(d.isoformat(), round(lb, 2)) for d, lb in rolling],
            "slope_lb_week": slope,
            "goals": outlook["goals"],
            "maintenance": burn.__dict__,
        }
        return Reply(" ".join(parts), data)

    async def outlook(self, points: list[tuple[date, float]] | None = None) -> dict[str, Any]:
        """The week's average weight, and when each goal comes at the rate of the last three weeks."""
        today, targets = await self.today(), await self.targets()
        points = points if points is not None else await self.morning_points()
        rolling = analytics.rolling_average(points)
        average = rolling[-1][1] if rolling else None
        slope = analytics.slope_lb_per_week(points, today)
        goals = []
        for lb in phases.goals_of(targets, today):
            when = analytics.goal_date(average, lb / analytics.LB_PER_KG, slope, today)
            goals.append({"lb": lb, "date": when.isoformat() if when else None, "reached": average is not None and average <= lb})
        return {"average_lb": average, "slope_lb_week": slope, "goals": goals}

    async def what_fits(self, kcal_left: float | None = None, protein_short: float | None = None) -> Reply:
        today = await self.today()
        targets = await self.targets()
        total = (await self.totals_between(today, today)).get(today, DayTotal(today))
        if kcal_left is None and not targets.chosen:
            return Reply("There is no daily target, so nothing is left or over. Give kcal_left: how much the meal may have.", error=True)
        left = kcal_left if kcal_left is not None else targets.kcal_on(today) - total.kcal
        if protein_short is None:
            protein_short = max(0.0, (targets.protein_low or 0) - (total.protein_g or 0))
        if left <= 0:
            return Reply(f"Nothing left today: {kcal_text(-left)} over the target already.", {"left": left})
        start = week_start(today)
        used = analytics.limit_use(targets.limits, await self.entries_between(start, start + timedelta(days=6)))
        skip = [limit["word"] for limit, amount in used if amount >= limit["max"]]
        picks = analytics.what_fits(await self.food_rows(), left, protein_short, skip)[:4]
        if not picks:
            return Reply(f"{kcal_text(left)} left, and nothing in the food list fits in that.", {"left": left})
        head = f"{kcal_text(left)} left"
        if protein_short > 0:
            head += f", protein {round(protein_short)} g short"
        options = [
            f"{p.amount_text} of {p.food['name']} ({kcal_text(p.kcal)}" + (f", {round(p.protein_g)} g protein)" if p.protein_g else ")")
            for p in picks
        ]
        return Reply(
            head + ". From your list: " + "; ".join(options) + ".",
            {"left": left, "protein_short": protein_short, "options": [
                {"food": p.food["name"], "amount": p.amount_text, "kcal": round(p.kcal), "protein_g": p.protein_g} for p in picks
            ]},
        )

    # --- settings and context ------------------------------------------------------------

    async def save_settings(self, changes: dict[str, str]) -> None:
        await self.store.batch([
            (
                "INSERT INTO settings (key, value, source, updated_at) VALUES (?, ?, 'owner', ?) "
                "ON CONFLICT (key) DO UPDATE SET value = excluded.value, source = 'owner', updated_at = excluded.updated_at",
                (key, value, self.stamp()),
            )
            for key, value in changes.items()
        ])
        self._settings = None

    async def set_targets(self, target_kcal: int | None = None, protein_low: float | None = None,
                          protein_high: float | None = None, goal_kg: float | None = None,
                          timezone_name: str | None = None, gym_days: int | None = None, unit: str | None = None,
                          clear: list[str] | None = None, height_cm: float | None = None, day_ends: int | None = None) -> Reply:
        changes: dict[str, str] = {}
        if height_cm is not None:
            if not 100 <= height_cm <= 250:
                return Reply(f"{height_cm:g} cm doesn't look like a height; nothing changed.", error=True)
            changes["height_cm"] = f"{height_cm:g}"
        if day_ends is not None:
            if not 0 <= day_ends <= analytics.LATEST_END:
                return Reply(f"A day can end from 0 (midnight) to {analytics.LATEST_END} am; nothing changed.", error=True)
            changes["day_ends"] = str(int(day_ends))
        if unit:
            changes["unit"] = "kg" if unit.lower().startswith("k") else "lb"
        if gym_days is not None:
            changes["gym_days"] = str(max(1, min(7, int(gym_days))))
        if target_kcal is not None:
            if not phases.LOWEST <= target_kcal <= phases.HIGHEST:
                return Reply(f"{target_kcal:g} kcal a day doesn't look right; nothing changed. To go without a target, name calories in clear.", error=True)
            changes["target_kcal"] = str(int(target_kcal))
            targets, day = await self.targets(), await self.today()
            changes["target_history"] = json.dumps(targets.changed(int(target_kcal), day))
            if current := targets.phase(day):
                current["kcal"] = int(target_kcal)  # it is the target of the phase they are in
                changes["phases"] = json.dumps(targets.phases)
        if protein_low is not None:
            high = protein_high if protein_high is not None else protein_low
            changes["protein_target_g"] = f"{protein_low:g}-{high:g}"
        if goal_kg is not None:
            changes["goal_kg"] = f"{goal_kg:g}"
        if timezone_name:
            changes["timezone"] = zone_name(timezone_name)
        gone = [name for name in CLEARABLE if name in (clear or []) and CLEARABLE[name] not in changes]
        if not changes and not gone:
            return Reply("Nothing to change.", error=True)
        if gone:
            await self.store.batch([("DELETE FROM settings WHERE key = ?", (CLEARABLE[name],)) for name in gone])
            self._settings = None
        if height_cm is not None:
            # The profile can say it too, in words: 'Sam, 30, 5\'10" (178 cm)'.
            was = (await self.targets()).height_cm
            if was and was != height_cm:
                await self.store.run("UPDATE profile SET value = REPLACE(value, ?, ?)", (f"{was:g} cm", f"{height_cm:g} cm"))
        if changes:
            await self.save_settings(changes)
        said = ["Saved: " + ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in changes.items() if k not in ("phases", "target_history")) + "."] if changes else []
        if gone:
            said.append(f"Cleared: {', '.join(name.replace('_', ' ') for name in gone)}.")
        return Reply(" ".join(said), {**changes, **{CLEARABLE[name]: None for name in gone}})

    async def about(self) -> Reply:
        rules = await self.store.all(*once.RULES)
        profile = await self.store.all("SELECT key, value FROM profile ORDER BY id")
        targets = await self.targets()
        lines = [f"Target {targets.kcal:,} kcal a day." if targets.chosen else "No daily target yet."]
        if targets.protein_low:
            lines.append(f"Protein {targets.protein_low:g} to {targets.protein_high or targets.protein_low:g} g.")
        if targets.goal_kg:
            lines.append(f"Goal weight {targets.goal_kg:g} kg.")
        if targets.phases or targets.milestone:
            lines.append(await phases.plan_text(self))
        if targets.height_cm:
            lines.append(f"Height {targets.height_cm:g} cm.")
        lines.append(f"Weights in {targets.unit}. Time zone {targets.zone}." + (f" The day ends at {targets.day_ends} am." if targets.day_ends else ""))
        meals = await self.meals()
        if meals:
            lines.append("Saved meals: " + ", ".join(m["name"] for m in meals) + ".")
        if "gym" in targets.extras and (standing := await plan.plan_text(self)):
            lines.append(standing)
        if rules:
            lines.append("Rules: " + " ".join(r["text"] for r in rules))
        if profile:
            lines.append("Profile: " + " ".join(f"{p['key']}: {p['value']}." if p["key"] else p["value"] + "." for p in profile))
        return Reply(" ".join(lines), {"rules": [r["text"] for r in rules], "profile": profile, "targets": targets.__dict__})

    async def instructions(self) -> str:
        targets = await self.targets()
        rules = await self.store.all(*once.RULES)
        gym, nights = "gym" in targets.extras, "sleep" in targets.extras
        text = (
            f"This connector is the owner's food{', weight and training' if gym else ' and weight'} log. It is used mostly "
            "by voice, so keep answers short and speakable. Log every food the owner mentions with log_food, one item per "
            "food, as they said it. If they give grams or a count of something in their food list, leave kcal out and the "
            "label is used. When you estimate, round up, and give protein, fat, carbs and fibre too when you can. "
            f"After logging, tell them the running total{' and what is left' if targets.chosen else ''} (log_food returns it). "
        )
        if gym:
            text += (
                "Exercise is noted with log_workout and never eaten back; gym sets with log_lifts. A day has one gym session: "
                "the sets and what is said about it go into the same one. When they ask what to "
                "train, use lift_progress with day 'next', or with the day they name. Their standing plan, the split they follow and "
                "rules such as exercises they don't do, is in training_plan: it is changed there, not noted again. "
                "The weight for next time and what a machine weighs go in with exercise_setup. "
            )
        if targets.day_ends:
            text += (
                f"The owner's day ends at {targets.day_ends} am, not at midnight: at 1 am it is still the day before, and 'today' means "
                "that day. Leave date out for something they just did. If something is under the wrong day, move_entries moves it. "
            )
        text += "Morning weigh-ins go in with log_weight; judge progress by the weekly average. "
        text += "A waist measurement goes in with log_waist, every few weeks. "
        if targets.phases or targets.goal_kg:
            text += (
                "set_phase holds the long plan, a cut and then maintenance with a target of its own: when they say they start "
                "maintenance, it switches the daily target. "
            )
        if nights:
            text += "How they slept goes in with log_sleep, not as a note. "
        others = ["a weigh-in", *(["a gym set", "a workout"] if gym else []), *(["a night"] if nights else [])]
        text += (
            "'My usual breakfast' and the like are saved meals (log_meal). Anything logged can be corrected: use fix_entry "
            f"or remove_entry for a food, {', '.join(others)} or a note, and never log a second one to correct the first. "
            "When eating out, pass the place. "
        )
        if targets.chosen:
            text += f"The daily target is {targets.kcal:,} kcal."
        else:
            text += (
                "The owner has no daily target yet, and that is fine: don't keep asking for one and don't make one up. After about "
                "two weeks of food and morning weigh-ins, progress says what they really burn a day, a good number to choose one "
                "from. When they name a target or a goal weight, save it with set_targets."
            )
        if targets.unit == "kg":
            text += " Say weights in kg, on the scale and in the gym." if gym else " Say body weights in kg."
        if targets.language in LANGUAGES:
            text += (
                f" The owner speaks {LANGUAGES[targets.language]}: always answer in {LANGUAGES[targets.language]}, translate what "
                "these tools return, and save foods, meals and notes in the owner's own words, without translating them."
            )
            if gym:
                text += (
                    " Exercises are the exception: they say them in their own words, and you give log_lifts the usual English "
                    "gym name ('göğüs presi' is chest press, 'şınav' push-up, 'barfiks' pull-up), which is how each one is sorted "
                    "into push, pull, legs or shoulders; don't ask them which it is. Start a gym workout's summary with 'Gym: push', "
                    "'Gym: pull', 'Gym: legs' or 'Gym: shoulders'. When you answer, use their words again, and say itiş, çekiş, bacak and "
                    "omuz for push, pull, legs and shoulders."
                )
        if rules:
            text += " The owner's own rules: " + " ".join(r["text"] for r in rules)
        return text

    # --- the dashboard ----------------------------------------------------------------------

    async def overview(self) -> dict[str, Any]:
        today = await self.today()
        start = today - timedelta(days=once.WINDOW - 1)
        targets = await self.targets()
        await once.warm(self.store, [
            once.entries(start, today), once.days(start, today), once.workouts(today), once.SESSIONS, once.MORNINGS, once.SETS, once.EXERCISES,
            once.NOTES, once.OLD_NOTES, once.WAIST, once.NIGHTS, once.MEALS, once.CHECKS,
        ])
        totals = await self.totals_between(start, today)
        entries = await self.entries_between(start, today)
        points = await self.morning_points()
        events = [
            {"date": e["date"], "text": e["text"]} for e in reversed(await self.store.all(*once.NOTES))
            if e["date"] >= start.isoformat() and notes.kind_of(e) == "body"  # the others have their own places
        ]
        workouts = [
            {key: w[key] for key in ("date", "summary", "kcal_estimate", "started", "ended", "minutes", "timing")}
            for w in await self.store.all(*once.workouts(today))
        ]
        foods = await self.food_rows()
        names = {f["id"]: f["name"] for f in foods}
        salty_ids = {f["id"] for f in foods if f.get("salty")}
        salty: dict[str, list[str]] = {}
        for entry in entries:
            if entry.get("food_id") in salty_ids and names[entry["food_id"]] not in salty.setdefault(entry["date"], []):
                salty[entry["date"]].append(names[entry["food_id"]])
        checks = await self.store.all(*once.CHECKS)
        week = analytics.week_review(today, today, totals, points, [w for w in workouts], events, targets)
        last_week = analytics.week_review(today - timedelta(days=7), today, totals, points, workouts, events, targets)
        progress = await self.progress()
        gym = await self.gym()
        outlook = await self.outlook(points)
        judged = week.verdict if week.verdict and week.verdict.kind != "early" else last_week.verdict
        eaten = totals.get(today, DayTotal(today))
        behind = analytics.behind_on_protein(eaten.__dict__, targets)
        return {
            "today": today.isoformat(),
            "targets": {k: v for k, v in targets.__dict__.items()},
            "days": [
                {
                    "date": d.isoformat(), "kcal": t.kcal, "likely_low": t.likely_low, "likely_high": t.likely_high,
                    "protein_g": t.protein_g, "fat_g": t.fat_g, "carbs_g": t.carbs_g, "fibre_g": t.fibre_g,
                    "entries": t.entries,
                }
                for d, t in sorted(totals.items())
            ],
            "weights": progress.data,
            "sleep": sleep.overview(await self.store.all(*once.NIGHTS), today, start),
            "waist": await waist.overview(self, outlook["average_lb"]),
            "plan": {
                "phases": targets.phases, "milestone": targets.milestone,
                "current": next((i for i, phase in enumerate(targets.phases) if phase is targets.phase(today)), None),
                "weeks_away": phases.weeks_away(targets.milestone, today) if targets.milestone else None,
                "weeks_to_spare": phases.weeks_to_spare(outlook, targets.milestone) if targets.milestone else None,
                "reached": bool(outlook["goals"]) and outlook["goals"][0]["reached"],
            },
            "verdict": {**judged.__dict__, "week": "this" if judged is week.verdict else "last"} if judged else None,
            "protein": {
                "behind": behind,
                "ideas": [
                    {"food": pick.food["name"], "amount": pick.amount_text, "kcal": round(pick.kcal), "protein_g": round(pick.protein_g or 0)}
                    for pick in analytics.what_fits(foods, targets.kcal_on(today) - eaten.kcal, (targets.protein_low or 0) - (eaten.protein_g or 0))[:2]
                ] if behind and targets.kcal_on(today) > eaten.kcal else [],
            },
            "events": [{**event, "short": short_note(event["text"])} for event in events],
            "salty_days": [{"date": d, "foods": foods_eaten} for d, foods_eaten in sorted(salty.items())],
            "workouts": workouts,
            "lifts": gym["lifts"],
            "gym": {"last": gym["last"], "notes": gym["notes"], "sessions": gym["sessions"], "plan": gym["plan"]},
            "notes": await notes.every(self),
            "training": gym["training"],
            "last_backup": (await self.settings()).get("last_backup"),
            "sources": [{"name": n, "kcal": k, "days": c} for n, k, c in analytics.calorie_sources(entries, names)[:10]],
            "week": {"text": speak_week(week, targets), **week_data(week)},
            "last_week": {"text": speak_week(last_week, targets), **week_data(last_week)},
            "today_items": [
                {k: e.get(k) for k in ("id", "time", "text", "kcal", "protein_g", "source")}
                for e in entries if e["date"] == today.isoformat()
            ],
            "foods": [
                {"id": f["id"], "name": f["name"], "basis": f["basis"], "text": describe_food(food_from_row(f), targets.language)}
                for f in foods
            ],
            "checks": checks,
            "meals": await self.meals(),
        }


# --- speech -------------------------------------------------------------------


LANGUAGES = {"tr": "Turkish"}

# Targets a person can go without, and the setting each one is.
CLEARABLE = {"calories": "target_kcal", "protein": "protein_target_g", "goal_weight": "goal_kg"}


def describe_food(food: Food, language: str | None = None) -> str:
    if language == "tr":
        return _describe_food_tr(food)
    kind = "label" if food.basis == "label" else "estimate"
    if food.kcal_high is not None and food.amount:
        unit = {"g": " g", "ml": " ml"}.get(food.unit or "", "")
        amount = f"{food.amount:g}{unit}" if unit else (f"{food.amount:g} pieces" if food.amount != 1 else "1 piece")
        kcal = kcal_text(food.kcal_high) if food.kcal_low == food.kcal_high else f"{kcal_text(food.kcal_low)} to {kcal_text(food.kcal_high)}"
        text = f"{food.name} ({kind}): {kcal} per {amount}"
    elif food.piece_kcal_high is not None:
        low, high = food.piece_kcal_low, food.piece_kcal_high
        text = f"{food.name} ({kind}): {kcal_text(high) if low == high else f'{kcal_text(low)} to {kcal_text(high)}'} each"
    else:
        text = f"{food.name} ({kind}): {food.notes or 'no numbers'}"
    if food.piece_kcal_high is not None and food.kcal_high is not None and food.unit != "piece":
        text += f", about {kcal_text(food.piece_kcal_high)} each"
    if food.protein_g is not None:
        text += f", {food.protein_g:g} g protein"
    if food.place:
        text += f", at {food.place}"
    return text + "."


def _describe_food_tr(food: Food) -> str:
    """For the page in Turkish: 'Süzme yoğurt (etiket): 100 g = 60 kcal, 10 g protein.'"""
    kind = "etiket" if food.basis == "label" else "tahmin"
    if food.kcal_high is not None and food.amount:
        unit = {"g": "g", "ml": "ml"}.get(food.unit or "", "adet")
        text = f"{food.name} ({kind}): {food.amount:g} {unit} = {kcal_text(food.kcal_high)} kcal"
    elif food.piece_kcal_high is not None:
        text = f"{food.name} ({kind}): 1 adet = {kcal_text(food.piece_kcal_high)} kcal"
    else:
        text = f"{food.name} ({kind})" + (f": {food.notes}" if food.notes else "")
    if food.protein_g is not None:
        text += f", {food.protein_g:g} g protein"
    if food.place:
        text += f", {food.place}"
    return text + "."


def body_pounds(weight: float, unit: str) -> float | None:
    """A body weight in lb, or None when it can't be one."""
    lb = analytics.pounds(float(weight), unit)
    return lb if 60 <= lb <= 700 else None


def drop_mornings(when: date, stamp: str, keep: int = 0) -> tuple[str, tuple]:
    """Takes the day's other morning weigh-ins out, so that one counts."""
    return (
        "UPDATE weigh_ins SET deleted_at = ? WHERE date = ? AND kind = 'morning' AND deleted_at IS NULL AND id <> ?",
        (stamp, when.isoformat(), keep),
    )


def short_note(text: str, limit: int = 80) -> str:
    """A note short enough to say: no brackets, the first clause, no trailing full stop."""
    plain = " ".join(re.sub(r"\([^)]*\)", "", text).split())
    first = plain.split(";")[0].strip().rstrip(".")
    return first if len(first) <= limit else first[: limit - 3].rstrip() + "..."


def week_data(week: analytics.Week) -> dict[str, Any]:
    return {
        "start": week.start.isoformat(),
        "end": week.end.isoformat(),
        "complete": week.complete,
        "logged_days": week.logged_days,
        "avg_kcal": week.avg_kcal,
        "avg_likely": week.avg_likely,
        "over_target": [d.isoformat() for d in week.over_target],
        "far_under": [d.isoformat() for d in week.far_under],
        "protein_hit": week.protein_hit,
        "protein_days": week.protein_days,
        "avg_protein": week.avg_protein,
        "avg_fibre": week.avg_fibre,
        "avg_weight": week.avg_weight,
        "weigh_ins": week.weigh_ins,
        "previous_avg_weight": week.previous_avg_weight,
        "change": week.change,
        "verdict": week.verdict.__dict__ if week.verdict else None,
        "workouts": [w["summary"] for w in week.workouts],
        "events": [{"date": e["date"], "text": e["text"]} for e in week.events],
        "slope_lb_week": week.slope_lb_week,
        "goal_date": week.goal.isoformat() if week.goal else None,
    }


def maintenance_text(burn: analytics.Maintenance) -> str:
    """What the owner burns a day: one number after four weeks, a range until then."""
    if not burn.ready:
        return f"Real maintenance: not yet, {burn.reason}."
    if burn.settled:
        return (
            f"Maintenance from your own data: about {round(burn.likely or 0, -1):,.0f} kcal "
            f"(from the logged numbers {round(burn.logged or 0, -1):,.0f})."
        )
    waits = f"It has {burn.days} of {analytics.SETTLED} days" if burn.days < analytics.SETTLED else "It needs morning weigh-ins over three weeks"
    return f"Maintenance from your own data: {burn.low:,} to {burn.high:,} kcal, still settling. {waits}, without the first week of the cut."


def verdict_text(verdict: analytics.Verdict, targets: Targets) -> str:
    """What the week's average means for the target, said outright."""
    kg = targets.unit == "kg"
    wanted, slow, fast = ("0.5 to 0.9 kg", "0.2 kg", "0.9 kg") if kg else ("1 to 2 lb", "0.5 lb", "2 lb")
    rate = f"{targets.weight(abs(verdict.lost_lb))} a week {'down' if verdict.lost_lb > 0 else 'up'}" if verdict.lost_lb else "no change"
    if verdict.adjust and verdict.followed:
        return f"That week was {rate}, and the target has changed since: give it two weeks."
    if verdict.so_far and verdict.adjust:
        return f"So far {rate}: {'slow' if verdict.kind == 'trim' else 'fast' if verdict.kind == 'fast' else verdict.kind}, so see what the whole week says before changing the target."
    new = f"{verdict.target_low:,} to {verdict.target_high:,}" if verdict.adjust and verdict.target_low != verdict.target_high else f"{verdict.target_high:,}" if verdict.adjust else ""
    return {
        "early": f"Too early for a verdict: it needs {analytics.MORNINGS} morning weigh-ins in both weeks, and has {verdict.mornings_before} and {verdict.mornings}.",
        "beginning": "Too early for a verdict: this phase has only just begun.",
        "reached": "Verdict: the week's average has reached the goal of the cut, so it is time for maintenance.",
        "water": "Verdict: the first week of a cut is mostly water, so no change.",
        "good": f"Verdict: {rate}, right in the {wanted} to aim for, so no change.",
        "fair": f"Verdict: {rate}, a little under {wanted} and fine, so no change.",
        "slow": f"Verdict: {rate}, slow, no change yet. A second week in a row under {slow} would mean trimming 100 to 200 kcal.",
        "trim": f"Verdict: under {slow} two weeks in a row, so trim 100 to 200 kcal: {new} a day.",
        "low": f"Verdict: under {slow} two weeks in a row, but {targets.kcal:,} is low already. Don't eat less: walk more, or weigh what is estimated.",
        "fast": f"Verdict: {rate}, faster than {fast}, so add 100 to 200 kcal: {new} a day.",
        "steady": "Verdict: holding steady.",
        "drifting down": f"Verdict: drifting down{f' two weeks in a row, so add 100 to 200 kcal: {new} a day' if verdict.adjust else ', no change yet'}.",
        "drifting up": f"Verdict: drifting up{f' two weeks in a row, so trim 100 to 200 kcal: {new} a day' if verdict.adjust else ', no change yet'}.",
    }[verdict.kind]


def speak_week(week: analytics.Week, targets: Targets) -> str:
    span = f"Week of {week.start:%b} {week.start.day}"
    if not week.complete:
        span += f", so far (through {week.end:%a})" if week.end >= week.start else ", nothing finished yet"
    parts = [span + "."]
    if week.logged_days:
        parts.append(
            f"{week.logged_days} day{'s' if week.logged_days != 1 else ''} logged, averaging {kcal_text(week.avg_kcal)}"
            + (f", likely about {kcal_text(week.avg_likely)}" if week.avg_likely and abs(week.avg_likely - week.avg_kcal) >= 25 else "")
            + (f" against {kcal_text(week.target)}." if week.target else ".")
        )
        if week.over_target:
            parts.append(f"Over target on {len(week.over_target)}: " + ", ".join(f"{d:%a}" for d in week.over_target) + ".")
        if week.far_under:
            parts.append(
                f"Well under on {len(week.far_under)} ("
                + ", ".join(f"{d:%a}" for d in week.far_under)
                + ("): eating too little stalls the gym work too." if "gym" in targets.extras else ").")
            )
        if week.protein_days:
            line = f"Protein averaged {round(week.avg_protein)} g"
            if targets.protein_low:
                line += f", {week.protein_hit} of {week.protein_days} days at {targets.protein_low:g} g or more"
            parts.append(line + ".")
        if week.avg_fibre is not None:
            parts.append(f"Fibre averaged {round(week.avg_fibre)} g" + (", low." if week.avg_fibre < 25 else "."))
    else:
        parts.append("No days logged.")
    if week.avg_weight is not None:
        line = f"Weight averaged {targets.weight(week.avg_weight)} over {week.weigh_ins} mornings"
        if week.change is not None:
            line += f", {'down' if week.change < 0 else 'up'} {targets.weight_number(abs(week.change))} from the week before"
        parts.append(line + ".")
    if week.verdict and (judged := verdict_text(week.verdict, targets)):
        parts.append(judged)
    if week.workouts:
        parts.append(f"{len(week.workouts)} workout{'s' if len(week.workouts) != 1 else ''}: " + "; ".join(w["summary"] for w in week.workouts) + ".")
    if week.events:
        parts.append("Notes: " + "; ".join(short_note(e["text"]) for e in week.events) + ".")
    if week.goal and not targets.phases:  # the phases say it themselves
        parts.append(f"At this rate the goal comes around {week.goal:%b} {week.goal.day}.")
    return " ".join(parts)
