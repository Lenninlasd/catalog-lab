"""Reads a price in Colombian pesos or euros from the text of a menu, without a model.

The extractor returns both a number and the literal text it came from. Reading that text again in code
catches conversion mistakes ("12 mil" returned as 12). It cannot catch a misread image: there the text is
wrong too.
"""

import re

# "2x20.000", "2 x $20.000", "2 por 20.000", "2 en 20.000": the price is what follows.
_MULTI_BUY = re.compile(r"^\s*(\d+)\s*(?:x|por|en)\s*[$€]?\s*(?=\d)", re.IGNORECASE)
_AMOUNT = re.compile(r"(\d[\d.,'’]*)\s*(mil\b|k\b)?", re.IGNORECASE)
_FREE = re.compile(r"\b(?:gratis|sin costo|free)\b", re.IGNORECASE)
# What can stand next to an amount without changing it. Anything else ("desde", "millón", "-") is a doubt.
_HARMLESS = re.compile(r"^\s*\+|[$€\s.]|c/u|\b(?:a|cop|eur|euros?|pesos?|cada uno|por persona)\b", re.IGNORECASE)
_GROUPED = re.compile(r"\d{1,3}(?:[.,'’]\d{3})+")
_GROUPED_WITH_CENTS = re.compile(r"(\d{1,3}(?:([.,])\d{3})+)(?!\2)[.,](\d{2})")
_DECIMAL = re.compile(r"\d+(?:[.,]\d{1,2})?")


def parse_price(text: str, currency: str) -> float | None:
    """The price, or None when the text does not hold exactly one clear amount, or has words it does not know.

    Free is 0.

    A bare number under 1000 in pesos means thousands ("12" is 12.000). From 100 to 999 that depends on the rest
    of the menu, which this function does not see (README, "Labels").
    """
    multi_buy = _MULTI_BUY.match(text)
    text = _MULTI_BUY.sub("", text)
    amounts = _AMOUNT.findall(text)
    if not amounts and _FREE.search(text):
        return 0
    if len(amounts) != 1 or _HARMLESS.sub("", _AMOUNT.sub("#", text)) != "#":
        return None
    number, unit = amounts[0]
    number = number.rstrip(".,'’")
    # "2x1" and "3x2" are offers, not prices.
    if multi_buy and not unit and number.isdigit() and int(number) <= int(multi_buy.group(1)):
        return None
    return _cop(number, unit) if currency == "COP" else _eur(number, unit)


def implausible(price: float, currency: str) -> bool:
    """A price that is possible, but that a person should look at again."""
    if currency == "COP":
        return 0 < price < 1000 or price != int(price)
    return price > 500 or price != round(price, 2)


def _cop(number: str, unit: str) -> int | None:
    if with_cents := _GROUPED_WITH_CENTS.fullmatch(number):
        return None if unit else _digits(with_cents.group(1))
    if _GROUPED.fullmatch(number):
        return None if unit else _digits(number)
    if not _DECIMAL.fullmatch(number):
        return None
    value = float(number.replace(",", "."))
    short = unit or value < 1000
    if not short and value != int(value):
        return None
    return round(value * 1000) if short else int(value)


def _eur(number: str, unit: str) -> float | None:
    if unit:
        return None
    if with_cents := _GROUPED_WITH_CENTS.fullmatch(number):
        return _digits(with_cents.group(1)) + int(with_cents.group(3)) / 100
    if _GROUPED.fullmatch(number):
        return _digits(number)
    return float(number.replace(",", ".")) if _DECIMAL.fullmatch(number) else None


def _digits(number: str) -> int:
    return int(re.sub(r"\D", "", number))
