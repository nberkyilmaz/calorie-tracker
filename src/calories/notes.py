"""Notes of every kind, and the list of all of them.

A note is about the body (it explains the weight chart), about training (it stands with the lifts), general,
or something to change in this app. Only the first two show anywhere but in the list.
"""

from __future__ import annotations

import re
from datetime import date
from typing import TYPE_CHECKING, Any

from .lifts import TRAINING_NOTE
from .reply import Reply, day_name

if TYPE_CHECKING:
    from .service import Tracker

Row = dict[str, Any]

KINDS = {
    "body": "on the weight chart", "training": "with the gym lifts", "general": "only in the list of notes", "app": "only in the list of notes",
}
LONG = 220  # characters: past this, a list says only how a note starts


def kind_of(row: Row) -> str:
    """Rows from before kinds were kept say it by how they start."""
    return row.get("kind") or ("training" if TRAINING_NOTE.match(row["text"]) else "body")


def as_kind(text: str, kind: str) -> str:
    """The text as it is kept: a training note starts by saying so."""
    text = text.strip()
    if kind == "training":
        return text if TRAINING_NOTE.match(text) else f"Training note: {text}"
    return TRAINING_NOTE.sub("", text, count=1).strip() if re.match(r"\s*training note\b", text, re.I) else text


def shown(row: Row) -> str:
    """The text for people, who see the kind beside it."""
    text = TRAINING_NOTE.sub("", row["text"], count=1).strip() if kind_of(row) == "training" else row["text"].strip()
    return text[:1].upper() + text[1:]


def start_of(row: Row) -> str:
    """A note in the day's detail: whole when it is short."""
    text = row["text"].strip().rstrip(".")
    if len(text) > 400:
        text = " ".join(text.split())[:397].rstrip() + "... (list_notes has all of it)"
    return text if kind_of(row) in ("body", "training") else f"({kind_of(row)}) {text}"


async def every(t: Tracker) -> list[Row]:
    """All notes, newest first, then the ones of the imported log, which have no date."""
    events, old = await t.store.many([
        ("SELECT * FROM events WHERE deleted_at IS NULL ORDER BY date DESC, id DESC", ()),
        ("SELECT * FROM notes WHERE deleted_at IS NULL AND COALESCE(section, '') NOT IN ('Header') ORDER BY id", ()),
    ])
    out = [{"id": f"n{row['id']}", "date": row["date"], "kind": kind_of(row), "text": shown(row)} for row in events]
    known = {row["text"] for row in events}
    return out + [
        {"id": f"i{row['id']}", "date": None, "kind": "old", "text": row["text"]}
        for row in old if row["text"] not in known and not (row["section"] or "").startswith("Daily detail")
    ]


async def list_notes(t: Tracker, about: str | None = None, search: str | None = None, full: bool = False) -> Reply:
    found = [note for note in await every(t) if (not about or note["kind"] == about)]
    if search:
        wanted = search.lower().split()
        found = [note for note in found if all(word in note["text"].lower() for word in wanted)]
    if not found:
        return Reply("No notes" + (f" about {about}" if about else "") + (f" with '{search}'" if search else "") + ".", {"notes": []})
    today = await t.today()
    whole = full or len(found) == 1

    def line(note: Row) -> str:
        when = day_name(date.fromisoformat(note["date"]), today) if note["date"] else "from the old log"
        text = " ".join(note["text"].split())
        if len(text) > LONG and not whole:
            text = text[: LONG - 3].rstrip() + "..."
        return f"[#{note['id']}] {when}, {note['kind']}: {text if text.endswith('...') else text.rstrip('.') + '.'}"

    count = f"{len(found)} note{'' if len(found) == 1 else 's'}"
    return Reply(f"{count}. " + " ".join(line(note) for note in found), {"notes": found})
