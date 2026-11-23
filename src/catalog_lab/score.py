"""Compares one extraction with its label: first pair the products, then score each field.

Prices never take part in the pairing. If they did, a wrong price could hide as a missing product.
"""

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from typing import Literal

from catalog_lab.prices import parse_cop
from catalog_lab.schema import Extraction, GoldenMenu, GoldenProduct, Product

# "sin" is not here: with and without an ingredient are different products.
_STOPWORDS = {"de", "del", "la", "el", "los", "las", "con", "y", "en"}
_QUANTITIES = (
    re.compile(r"\b(\d+)\s*(?:unidades|unidad|unds|und|uds|ud)\b"),
    re.compile(r"\b(?:x|por)\s*(\d+)\b"),
)
_MIN_SIMILARITY = 0.6

PriceOutcome = Literal["correct", "wrong", "missing", "guessed", "correct_null"]


def normalize(text: str) -> list[str]:
    """Words without case, accents, punctuation, or filler, and with one spelling for quantities ("x6")."""
    plain = unicodedata.normalize("NFKD", text.lower())
    plain = "".join(char for char in plain if not unicodedata.combining(char))
    plain = re.sub(r"[^\w\s]|_", " ", plain)
    for pattern in _QUANTITIES:
        plain = pattern.sub(r"x\1", plain)
    words = plain.split()
    return [word for word in words if word not in _STOPWORDS] or words


def price_warnings(product: Product) -> list[str]:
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
    golden: GoldenProduct
    extracted: Product

    @property
    def price(self) -> PriceOutcome:
        if self.golden.price is None:
            return "correct_null" if self.extracted.price is None else "guessed"
        if self.extracted.price is None:
            return "missing"
        return "correct" if self.extracted.price == self.golden.price else "wrong"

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
    missed: list[GoldenProduct] = field(default_factory=list)
    invented: list[Product] = field(default_factory=list)

    @property
    def clean(self) -> bool:
        """What a trap needs: the right verdict, every product, none invented, and no bad price."""
        prices_ok = all(pair.price in ("correct", "correct_null") for pair in self.pairs)
        return self.is_menu_ok and not self.missed and not self.invented and prices_ok


def score_menu(golden: GoldenMenu, extraction: Extraction) -> MenuScore:
    candidates = []
    for g_index, expected in enumerate(golden.products):
        for e_index, actual in enumerate(extraction.products):
            full = _dice(_tokens(expected), _tokens(actual))
            name = _dice(normalize(expected.name), normalize(actual.name))
            if max(full, name) >= _MIN_SIMILARITY:
                candidates.append((-(full + name), g_index, e_index))

    paired: dict[int, int] = {}
    used: set[int] = set()
    for _, g_index, e_index in sorted(candidates):
        if g_index not in paired and e_index not in used:
            paired[g_index] = e_index
            used.add(e_index)

    return MenuScore(
        golden=golden,
        is_menu_ok=golden.is_menu == extraction.is_menu,
        pairs=[Pair(golden.products[g], extraction.products[e]) for g, e in sorted(paired.items())],
        missed=[product for i, product in enumerate(golden.products) if i not in paired],
        invented=[product for i, product in enumerate(extraction.products) if i not in used],
    )


def _tokens(product: GoldenProduct | Product) -> list[str]:
    return normalize(f"{product.name} {product.variant or ''}")


def _dice(left: list[str], right: list[str]) -> float:
    if not left or not right:
        return 0.0
    shared = sum((Counter(left) & Counter(right)).values())
    return 2 * shared / (len(left) + len(right))
