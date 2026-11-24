"""Loads the menus and their labels, and finds mistakes in them before any paid call."""

from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from catalog_lab.prices import implausible
from catalog_lab.prompt import SYSTEM_PROMPT
from catalog_lab.schema import GoldenMenu, Item
from catalog_lab.score import identity, normalize

MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".txt": "text/plain",
}
# Base64 grows a file by a third, so this stays well below the 32 MB request limit.
MAX_FILE_BYTES = 20 * 1024 * 1024


@dataclass(frozen=True)
class Case:
    path: Path
    golden: GoldenMenu


def load_cases(data: Path) -> tuple[list[Case], list[str]]:
    """The labelled menus of `data/menus` and `data/golden`, and the problems that must be fixed first."""
    cases: list[Case] = []
    problems: list[str] = []
    menus = {p.name: p for p in sorted((data / "menus").glob("*")) if not p.name.startswith(".")}
    labelled: set[str] = set()

    for path in sorted((data / "golden").glob("*.json")):
        try:
            golden = GoldenMenu.model_validate_json(path.read_text(encoding="utf-8"))
        except ValidationError as error:
            for detail in error.errors():
                where = ".".join(str(part) for part in detail["loc"])
                problems.append(f"golden/{path.name}: {where}: {detail['msg']}")
            continue
        if golden.file in labelled:
            problems.append(f"golden/{path.name}: {golden.file} is already labelled in another file")
            continue
        labelled.add(golden.file)
        problems += [f"golden/{path.name}: {problem}" for problem in _golden_problems(golden)]
        if golden.file not in menus:
            problems.append(f"golden/{path.name}: menus/{golden.file} does not exist")
            continue
        cases.append(Case(menus[golden.file], golden))

    for name, path in menus.items():
        problems += [f"menus/{name}: {problem}" for problem in _file_problems(path)]
        if name not in labelled:
            problems.append(f"menus/{name}: no label in golden/")
    return cases, problems


def _file_problems(path: Path) -> list[str]:
    suffix = path.suffix.lower()
    if suffix in {".heic", ".heif"}:
        return [f"convert it first: sips -s format jpeg '{path.name}' --out '{path.stem}.jpg'"]
    if suffix not in MEDIA_TYPES:
        return [f"unsupported type {suffix or '(none)'}; use {', '.join(MEDIA_TYPES)}"]
    if path.stat().st_size > MAX_FILE_BYTES:
        return ["larger than 20 MB"]
    return []


def _golden_problems(golden: GoldenMenu) -> list[str]:
    problems: list[str] = []
    if golden.trap == "not_a_menu" and golden.is_menu:
        problems.append('a "not_a_menu" trap must have "is_menu": false')
    if not golden.is_menu and golden.items:
        problems.append('"is_menu" is false, but there are products')
    if golden.is_menu and not golden.items:
        problems.append('"is_menu" is true, but there are no products')
    for category in golden.categories:
        if not normalize(category.name):
            problems.append("a category has an empty name")
        if not category.products:
            problems.append(f"{category.name}: a category with no products")

    seen: set[tuple] = set()
    prompt = " ".join(normalize(SYSTEM_PROMPT))
    for product in golden.items:
        label = str(product)
        if not normalize(product.name):
            problems.append("a product has an empty name")
            continue
        if problem := _price_problem(product):
            problems.append(f"{label}: {problem}")
        # With another price it is a second product that the menu calls the same. `doubts` names it.
        if (identity(product), product.price) in seen:
            problems.append(f"{label}: labelled twice")
        seen.add((identity(product), product.price))
        if f" {' '.join(normalize(product.name))} " in f" {prompt} ":
            problems.append(f"{label}: the name appears in the prompt, which would inflate the score")
    return problems


def _price_problem(product: Item) -> str | None:
    price = product.price
    if price is None or price == 0:  # 0 is free.
        return None
    if price < 0:
        return f"price {price} is negative"
    if product.currency == "EUR":
        return f"price {price} has more than 2 decimals" if price != round(price, 2) else None
    if not isinstance(price, int):
        return f'price {price} has decimals. Is the menu in euros? Add "currency": "EUR"'
    return f"price {price} is in whole pesos? 12 mil is 12000" if price < 100 else None


def doubts(golden: GoldenMenu) -> list[str]:
    """What is allowed in a label, but worth a second look."""
    found = [f"{item}: {item.price} {item.currency} is unlikely" for item in golden.items
             if item.price is not None and implausible(item.price, golden.currency)]
    times = Counter(identity(item) for item in golden.items)
    names = {identity(item): str(item) for item in golden.items}
    return found + [f"{names[key]}: {count} times with different prices" for key, count in times.items() if count > 1]
