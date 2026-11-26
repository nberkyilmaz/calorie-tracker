"""Small text helpers shared by the parser and the food matcher."""

from __future__ import annotations

import re
from datetime import date

NUMBER = r"\d[\d,]*(?:\.\d+)?"


def to_number(text: str) -> float:
    """'1,610' -> 1610.0"""
    return float(text.replace(",", ""))


def to_int(text: str) -> int:
    return int(round(to_number(text)))


def split_top_level(text: str, sep: str = ",") -> list[str]:
    """Split on `sep`, but not inside brackets: 'a (b, c), d' -> ['a (b, c)', 'd']."""
    parts: list[str] = []
    depth = 0
    current: list[str] = []
    for ch in text:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        if ch == sep and depth == 0:
            parts.append("".join(current).strip())
            current = []
        else:
            current.append(ch)
    parts.append("".join(current).strip())
    return parts


def strip_brackets(text: str) -> str:
    return re.sub(r"\([^)]*\)", " ", text)


def short_date(day: date) -> str:
    """date(2026, 11, 18) -> 'Nov 18'"""
    return f"{day:%b} {day.day}"
