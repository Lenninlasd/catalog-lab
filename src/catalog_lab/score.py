"""Compares one extraction with its label: first pair the products, then score each field.

Prices never take part in the pairing. If they did, a wrong price could hide as a missing product.
"""

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from typing import Literal

from catalog_lab.prices import parse_cop
from catalog_lab.schema import Extraction, GoldenMenu, Item

# "sin" is not here: with and without an ingredient are different products.
_STOPWORDS = {"de", "del", "la", "el", "los", "las", "con", "y", "en"}
_QUANTITIES = (
    re.compile(r"\b(\d+)\s*(?:unidades|unidad|unds|und|uds|ud)\b"),
    re.compile(r"\b(?:x|por)\s*(\d+)\b"),
)
_MIN_SIMILARITY = 0.6

PriceOutcome = Literal["correct", "wrong", "missing", "guessed", "correct_null"]
CategoryOutcome = Literal["correct", "wrong", "none"]


def normalize(text: str) -> list[str]:
    """Words without case, accents, punctuation, or filler, and with one spelling for quantities ("x6")."""
    plain = unicodedata.normalize("NFKD", text.lower())
    plain = "".join(char for char in plain if not unicodedata.combining(char))
    plain = re.sub(r"[^\w\s]|_", " ", plain)
    for pattern in _QUANTITIES:
        plain = pattern.sub(r"x\1", plain)
    words = plain.split()
    return [word for word in words if word not in _STOPWORDS] or words


def price_warnings(product: Item) -> list[str]:
    """What code alone can see is doubtful about a price. In the product, these ask the owner to look."""
    if product.price is None:
        return []
    if product.price_text is None:
        return ["no_source"]
    parsed = parse_cop(product.price_text)
    if parsed is None:
        return ["unverified"]
    return [] if parsed == product.price else ["mismatch"]


@dataclass(frozen=True)
class Pair:
    golden: Item
    extracted: Item

    @property
    def price(self) -> PriceOutcome:
        if self.golden.price is None:
            return "correct_null" if self.extracted.price is None else "guessed"
        if self.extracted.price is None:
            return "missing"
        return "correct" if self.extracted.price == self.golden.price else "wrong"

    @property
    def category(self) -> CategoryOutcome:
        expected, actual = normalize(self.golden.category or ""), normalize(self.extracted.category or "")
        if not expected and not actual:
            return "none"
        return "correct" if sorted(expected) == sorted(actual) else "wrong"

    @property
    def flagged(self) -> bool:
        return bool(price_warnings(self.extracted))

    @property
    def name_ok(self) -> bool:
        return sorted(_tokens(self.golden)) == sorted(_tokens(self.extracted))

    @property
    def invented_description(self) -> bool:
        return self.golden.description is None and self.extracted.description is not None


@dataclass
class MenuScore:
    golden: GoldenMenu
    is_menu_ok: bool
    pairs: list[Pair] = field(default_factory=list)
    missed: list[Item] = field(default_factory=list)
    invented: list[Item] = field(default_factory=list)

    @property
    def clean(self) -> bool:
        """What a trap needs: the right verdict, every product, none invented, and no bad price."""
        prices_ok = all(pair.price in ("correct", "correct_null") for pair in self.pairs)
        return self.is_menu_ok and not self.missed and not self.invented and prices_ok


def score_menu(golden: GoldenMenu, extraction: Extraction) -> MenuScore:
    expected_items, actual_items = golden.items, extraction.items
    candidates = []
    for g_index, expected in enumerate(expected_items):
        for e_index, actual in enumerate(actual_items):
            full = _dice(_tokens(expected), _tokens(actual))
            name = _dice(normalize(expected.name), normalize(actual.name))
            if max(full, name) >= _MIN_SIMILARITY:
                # The category only decides between equal names, so a wrong one cannot hide as a missing product.
                category = _dice(normalize(expected.category or ""), normalize(actual.category or ""))
                candidates.append((-(full + name), -category, g_index, e_index))

    paired: dict[int, int] = {}
    used: set[int] = set()
    for _, _, g_index, e_index in sorted(candidates):
        if g_index not in paired and e_index not in used:
            paired[g_index] = e_index
            used.add(e_index)

    return MenuScore(
        golden=golden,
        is_menu_ok=golden.is_menu == extraction.is_menu,
        pairs=[Pair(expected_items[g], actual_items[e]) for g, e in sorted(paired.items())],
        missed=[item for i, item in enumerate(expected_items) if i not in paired],
        invented=[item for i, item in enumerate(actual_items) if i not in used],
    )


def _tokens(product: Item) -> list[str]:
    return normalize(f"{product.name} {product.variant or ''}")


def _dice(left: list[str], right: list[str]) -> float:
    if not left or not right:
        return 0.0
    shared = sum((Counter(left) & Counter(right)).values())
    return 2 * shared / (len(left) + len(right))
