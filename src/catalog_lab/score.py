"""Compares one extraction with its label: first pair the products, then score each field.

Prices take no part in the pairing, except between products that the label itself cannot tell apart. If they did, a wrong
price could hide as a missing product.
"""

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from typing import Literal

from catalog_lab.prices import implausible, parse_price
from catalog_lab.schema import Currency, Extraction, GoldenMenu, Item

# "sin" is not here: with and without an ingredient are different products.
_STOPWORDS = {"de", "del", "la", "el", "los", "las", "con", "y", "en"}
_QUANTITIES = (
    re.compile(r"\b(\d+)\s*(?:unidades|unidad|unds|und|uds|ud)\b"),
    re.compile(r"\b(?:x|por)\s*(\d+)\b"),
)
_MIN_SIMILARITY = 0.6

PriceOutcome = Literal["correct", "wrong", "missing", "guessed", "correct_null"]
CategoryOutcome = Literal["correct", "wrong", "created", "none"]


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
    if product.currency is None:
        return ["no_currency"]
    warnings = ["unlikely"] if implausible(product.price, product.currency) else []
    if product.price_text is None:
        return ["no_source", *warnings]
    parsed = parse_price(product.price_text, product.currency)
    if parsed is None:
        return ["unverified", *warnings]
    return warnings if parsed == product.price else ["mismatch", *warnings]


def half_names(items: list[Item]) -> list[Item]:
    """Entries that look like half of a name in two lines: no price, no description, and a priced neighbour."""
    found = []
    for index, item in enumerate(items):
        if item.price is None and item.price_text is None and item.description is None:
            around = items[max(index - 1, 0):index] + items[index + 1:index + 2]
            if any(other.category == item.category and other.price is not None for other in around):
                found.append(item)
    return found


def identity(product: Item) -> tuple[tuple[str, ...], ...]:
    """What tells a product from the others. The same name in two categories is two products."""
    return tuple(normalize(product.category or "")), tuple(sorted(_tokens(product)))


@dataclass(frozen=True)
class Pair:
    golden: Item
    extracted: Item
    headings: frozenset[str] = frozenset()  # Those of the menu, and each part of the nested ones.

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
        # Spaces do not count: some headings join two words, and a reader cannot tell.
        if sorted(expected) == sorted(actual) or "".join(expected) == "".join(actual):
            return "correct"
        # With no heading in the menu, a name of the model's own is as good as none, unless it is another heading.
        return "created" if not expected and "".join(actual) not in self.headings else "wrong"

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
    currency: Currency | None = None
    pairs: list[Pair] = field(default_factory=list)
    missed: list[Item] = field(default_factory=list)
    invented: list[Item] = field(default_factory=list)
    halves: list[Item] = field(default_factory=list)

    @property
    def has_currency(self) -> bool:
        """A menu with nothing but free products, or no prices, shows no currency."""
        return any(item.price for item in self.golden.items)

    @property
    def currency_ok(self) -> bool:
        return not self.has_currency or self.currency == self.golden.currency

    @property
    def clean(self) -> bool:
        """What a trap needs: the right verdict and currency, every product, none invented, and no bad price."""
        prices_ok = all(pair.price in ("correct", "correct_null") for pair in self.pairs)
        return self.is_menu_ok and self.currency_ok and not self.missed and not self.invented and prices_ok


def score_menu(golden: GoldenMenu, extraction: Extraction) -> MenuScore:
    expected_items, actual_items = golden.items, extraction.items
    times = Counter(identity(item) for item in expected_items)
    names = [category.name for category in golden.categories]
    headings = frozenset("".join(normalize(part)) for name in names for part in (name, *name.split("/")))
    candidates = []
    for g_index, expected in enumerate(expected_items):
        for e_index, actual in enumerate(actual_items):
            full = _dice(_tokens(expected), _tokens(actual))
            name = _dice(normalize(expected.name), normalize(actual.name))
            if max(full, name) >= _MIN_SIMILARITY:
                # The category only decides between equal names, so a wrong one cannot hide as a missing product.
                category = _dice(normalize(expected.category or ""), normalize(actual.category or ""))
                # Two products with one identity are compared as a set of prices: the menu gives nothing else.
                same_price = times[identity(expected)] > 1 and expected.price == actual.price
                candidates.append((-(full + name), -category, not same_price, g_index, e_index))

    paired: dict[int, int] = {}
    used: set[int] = set()
    for *_, g_index, e_index in sorted(candidates):
        if g_index not in paired and e_index not in used:
            paired[g_index] = e_index
            used.add(e_index)

    return MenuScore(
        golden=golden,
        is_menu_ok=golden.is_menu == extraction.is_menu,
        currency=extraction.currency,
        pairs=[Pair(expected_items[g], actual_items[e], headings) for g, e in sorted(paired.items())],
        missed=[item for i, item in enumerate(expected_items) if i not in paired],
        invented=[item for i, item in enumerate(actual_items) if i not in used],
        halves=half_names(actual_items),
    )


def _tokens(product: Item) -> list[str]:
    return normalize(f"{product.name} {product.variant or ''}")


def _dice(left: list[str], right: list[str]) -> float:
    if not left or not right:
        return 0.0
    shared = sum((Counter(left) & Counter(right)).values())
    return 2 * shared / (len(left) + len(right))
