"""Foods: the label table, the estimates list, and matching log entries to them.

A food keeps its calories for a stated amount ("130 per 40 g", "240 per bar"),
the way the label gives them, and works out what any other amount should come to.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from .text import NUMBER, split_top_level, to_number


@dataclass
class Food:
    id: int
    name: str
    basis: str  # "label" (read off a package) or "estimate" (a rule of thumb)
    source_text: str
    notes: str | None = None
    # Calories for `amount` of `unit` (g, ml or piece). A range when the source gives one.
    kcal_low: float | None = None
    kcal_high: float | None = None
    amount: float | None = None
    unit: str | None = None
    amount_grams: float | None = None  # grams in `amount`, when known
    pieces: float | None = None  # pieces in `amount`, when known
    piece_kcal_low: float | None = None
    piece_kcal_high: float | None = None
    # Nutrients for the same `amount`.
    protein_g: float | None = None
    fat_g: float | None = None
    carbs_g: float | None = None
    fibre_g: float | None = None
    salty: bool = False
    place: str | None = None

    def expected_kcal(
        self,
        grams: float | None = None,
        ml_low: float | None = None,
        ml_high: float | None = None,
        count: float | None = None,
    ) -> tuple[float, float] | None:
        """What an amount should come to by this food's numbers, as (low, high)."""
        if self.kcal_low is not None and self.kcal_high is not None:
            if grams is not None and self.amount_grams:
                return (self.kcal_low * grams / self.amount_grams, self.kcal_high * grams / self.amount_grams)
            if ml_low is not None and self.unit == "ml" and self.amount:
                high_ml = ml_high if ml_high is not None else ml_low
                return (self.kcal_low * ml_low / self.amount, self.kcal_high * high_ml / self.amount)
        if count is not None and self.piece_kcal_low is not None and self.piece_kcal_high is not None:
            return (count * self.piece_kcal_low, count * self.piece_kcal_high)
        return None

    def per_100g(self) -> float | None:
        if self.kcal_high is None or not self.amount_grams:
            return None
        return self.kcal_high * 100 / self.amount_grams

    def protein_per_100g(self) -> float | None:
        if self.protein_g is None or not self.amount_grams:
            return None
        return self.protein_g * 100 / self.amount_grams


# --- reading foods ---------------------------------------------------------

LABEL_KCAL = re.compile(
    rf"^(?:about\s+)?(?P<lo>{NUMBER})(?:\s*to\s*(?P<hi>{NUMBER}))?\s+per\s+(?P<basis>.+)$", re.I
)
BASIS = re.compile(r"^(?P<amt>\d+(?:\.\d+)?)?\s*(?P<unit>[^\W\d_]+)?(?:\s+(?P<extra>[^\W\d_]+))?$")
PAREN_GRAMS = re.compile(r"^(?P<n>\d+(?:\.\d+)?)\s*g$", re.I)
PAREN_PIECES = re.compile(r"^(?P<n>\d+(?:\.\d+)?)\s*[^\W\d_]+$")
PIECE_KCAL = re.compile(
    r"(?<![\d.])(?:about\s+)?(?P<n>\d+(?:\.\d+)?)\s+"
    r"(?:each|per\s+(?:piece|date|square|bar|biscuit|egg|slice|cookie|wrap|skewer))\b",
    re.I,
)
NUTRIENT = re.compile(
    r"(?<![\d.])(?P<n>\d+(?:\.\d+)?)\s*g\s+(?P<what>protein|fat|carbs?|carbohydrates?|fib(?:re|er))\b", re.I
)
PER_AMOUNT = re.compile(
    rf"(?<![\d.])(?:about\s+)?(?P<lo>{NUMBER})(?:\s*to\s*(?P<hi>{NUMBER}))?\s*(?:kcal\s*)?"
    rf"(?:and\s+(?P<protein>{NUMBER})\s*g\s+protein\s*)?per\s+(?P<amt>{NUMBER})\s*g\b",
    re.I,
)
EACH = re.compile(rf"(?<![\d.])(?:about\s+)?(?P<lo>{NUMBER})(?:\s*to\s*(?P<hi>{NUMBER}))?\s+each\b", re.I)
BARE = re.compile(rf"^(?:about\s+)?(?P<lo>{NUMBER})(?:\s*to\s*(?P<hi>{NUMBER}))?$", re.I)

GRAM_UNITS = {"g", "gram", "grams"}
ML_UNITS = {"ml"}


def _range(match: re.Match) -> tuple[float, float]:
    low = to_number(match["lo"])
    high = to_number(match["hi"]) if match["hi"] else low
    return low, high


def parse_label_row(food_id: int, name: str, calories: str, notes: str, source_text: str) -> Food:
    """One row of the label table: | Food | Calories | Notes |."""
    food = Food(food_id, name.strip(), "label", source_text, notes=notes.strip() or None)
    match = LABEL_KCAL.match(calories.strip())
    if match:
        food.kcal_low, food.kcal_high = _range(match)
        _apply_basis(food, match["basis"])
    _apply_notes(food, notes)
    return food


def _apply_basis(food: Food, basis: str) -> None:
    """'40 g', '250 ml', 'bar', '3 pieces (72 g)', '40 g (10 squares)', '75 g pack'."""
    brackets = re.findall(r"\(([^)]*)\)", basis)
    main = re.sub(r"\([^)]*\)", " ", basis).strip()
    match = BASIS.match(main)
    if not match:
        return
    amount = float(match["amt"]) if match["amt"] else None
    unit = (match["unit"] or "").lower()
    extra = (match["extra"] or "").lower()
    if unit in GRAM_UNITS:
        food.unit, food.amount, food.amount_grams = "g", amount, amount
        if extra:  # "75 g pack": one pack is the whole amount
            food.pieces = 1
    elif unit in ML_UNITS:
        food.unit, food.amount = "ml", amount
    elif unit:
        food.unit, food.amount = "piece", amount or 1
        food.pieces = food.amount
    for inner in (b.strip() for b in brackets):
        if (grams := PAREN_GRAMS.match(inner)) and food.unit == "piece":
            food.amount_grams = float(grams["n"])
        elif (pieces := PAREN_PIECES.match(inner)) and food.unit == "g":
            food.pieces = float(pieces["n"])
    if food.pieces and food.kcal_low is not None and food.kcal_high is not None:
        food.piece_kcal_low = food.kcal_low / food.pieces
        food.piece_kcal_high = food.kcal_high / food.pieces


def _apply_notes(food: Food, notes: str | None) -> None:
    if not notes:
        return
    if match := PIECE_KCAL.search(notes):  # "about 40 per date", "50 each": the owner's own figure wins
        food.piece_kcal_low = food.piece_kcal_high = float(match["n"])
    for match in NUTRIENT.finditer(notes):
        what = match["what"].lower()
        key = (
            "protein_g" if what == "protein"
            else "fat_g" if what == "fat"
            else "carbs_g" if what.startswith("carb")
            else "fibre_g"
        )
        if getattr(food, key) is None:
            setattr(food, key, float(match["n"]))
    food.salty = food.salty or "salty" in notes.lower()


def parse_estimate(food_id: int, line: str) -> Food | None:
    """One line of the estimates list: 'Boiled chicken breast: 165 kcal and 30 g protein per 100 g'."""
    name, sep, rest = line.partition(": ")
    if not sep:
        return None
    rest = rest.strip()
    food = Food(food_id, name.strip(), "estimate", line, notes=rest)
    if match := PER_AMOUNT.search(rest):
        food.kcal_low, food.kcal_high = _range(match)
        food.unit = "g"
        food.amount = food.amount_grams = to_number(match["amt"])
        if match["protein"]:
            food.protein_g = to_number(match["protein"])
    if match := EACH.search(rest) or BARE.match(rest):
        food.piece_kcal_low, food.piece_kcal_high = _range(match)
    food.salty = "salty" in rest.lower()
    return food


# --- matching entries to foods ---------------------------------------------

WORD = re.compile(r"[^\W\d_]+")
STOPWORDS = {
    "a", "an", "the", "of", "with", "and", "or", "at", "in", "on", "for", "to", "no", "per",
    "about", "plus", "some", "little", "more", "half", "extra", "without", "from", "each", "type",
    "ve", "ile", "bir", "adet", "tane",  # Turkish: and, with, a, pieces
}
# How it was made or served: says nothing about which food it is.
PREPARATION = {
    "baked", "boiled", "roasted", "cooked", "raw", "fried", "grilled", "homemade", "fresh",
    "frozen", "plain", "skinless", "skin", "off", "removed", "flaked", "drained", "peeled",
    "unpeeled", "light", "regular", "large", "small", "jumbo",
}
# What it came in: not the food itself.
CONTAINERS = {"tray", "pack", "piece", "meat", "can"}


def singular(word: str) -> str:
    if len(word) > 3 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("oes"):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def plain(text: str) -> str:
    """Lower case, without accents: speech-to-text writes 'Liberte' as often as 'Liberté'."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).replace("ı", "i")


def words(text: str) -> list[str]:
    text = re.sub(r"\([^)]*\)", " ", plain(text))
    out = []
    for word in WORD.findall(text):
        word = singular(word)
        if len(word) < 2 or word in STOPWORDS or word in PREPARATION:
            continue
        out.append(word)
    return out


def head_word(name: str) -> str | None:
    """The word that says what the food is: 'Milk chocolate covered almonds' -> 'almond'."""
    first = split_top_level(name)[0]
    kept = [w for w in words(first) if w not in CONTAINERS]
    return kept[-1] if kept else None


def match_food(entry_name: str, entry_text: str, foods: list[Food]) -> Food | None:
    """The food an entry is about, or None.

    One name has to contain the other ("Albacore tuna" and "Ocean's albacore flaked
    white tuna"), and the entry has to mention the food's head word, so "Milk chocolate"
    is not taken for "Milk chocolate covered almonds".
    """
    entry_words = set(words(entry_name)) - CONTAINERS
    if not entry_words:
        return None
    all_words = set(words(entry_text))
    best: Food | None = None
    best_score = 0.0
    for food in foods:
        food_words = set(words(food.name)) - CONTAINERS
        if not food_words or not (entry_words <= food_words or food_words <= entry_words):
            continue
        head = head_word(food.name)
        if head and head not in all_words:
            continue
        score = len(entry_words & food_words) / len(entry_words | food_words)
        if food.basis == "label":
            score += 0.001  # a label beats a rule of thumb on a tie
        if score > best_score:
            best, best_score = food, score
    return best
