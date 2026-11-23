"""Reads a Colombian peso price from the text of a menu, without a model.

The extractor returns both a number and the literal text it came from. Reading that text again in code
catches conversion mistakes ("12 mil" returned as 12). It cannot catch a misread image: there the text is
wrong too.
"""

import re

# "2x20.000", "2 x $20.000", "2 por 20.000", "2 en 20.000": the price is what follows.
_MULTI_BUY = re.compile(r"^\s*\d+\s*(?:x|por|en)\s*\$?\s*(?=\d)", re.IGNORECASE)
_AMOUNT = re.compile(r"(\d[\d.,'’]*)\s*(mil\b|k\b)?", re.IGNORECASE)
_GROUPED = re.compile(r"\d{1,3}(?:[.,'’]\d{3})+")
_GROUPED_WITH_CENTS = re.compile(r"(\d{1,3}(?:([.,])\d{3})+)(?!\2)[.,]\d{2}")
_DECIMAL = re.compile(r"\d+(?:[.,]\d{1,2})?")


def parse_cop(text: str) -> int | None:
    """The price in whole pesos, or None when the text does not hold exactly one clear amount.

    A bare number under 100 means thousands ("12" is 12.000). From 100 to 999 it is ambiguous (500 pesos,
    or 500 thousand) and gives None. The prompt and the labels follow the same rule (README, "Labels").
    """
    amounts = _AMOUNT.findall(_MULTI_BUY.sub("", text))
    if len(amounts) != 1:
        return None
    number, unit = amounts[0]
    number = number.rstrip(".,'’")

    if unit:
        if not _DECIMAL.fullmatch(number):
            return None
        return _positive(round(float(number.replace(",", ".")) * 1000))
    if with_cents := _GROUPED_WITH_CENTS.fullmatch(number):
        return _positive(_digits(with_cents.group(1)))
    if _GROUPED.fullmatch(number):
        return _positive(_digits(number))
    if not number.isdigit():
        return None  # "12.5" with no unit

    value = int(number)
    if value < 100:
        return _positive(value * 1000)
    return value if value >= 1000 else None


def _digits(number: str) -> int:
    return int(re.sub(r"\D", "", number))


def _positive(value: int) -> int | None:
    return value if value > 0 else None
