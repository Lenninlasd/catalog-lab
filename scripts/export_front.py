"""Exports the saved answers of one model to the JSON files that the store mock-up of alameda-dir reads.

    uv run python scripts/export_front.py runs/<date> --out <alameda-dir>/playground/src/store/data.local

It calls no model. It writes only to a folder that git ignores: the menus belong to their owners.
"""

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from catalog_lab.dataset import MEDIA_TYPES
from catalog_lab.extract import MODELS
from catalog_lab.schema import Extraction, GoldenMenu, Item
from catalog_lab.score import half_names, price_warnings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("run", type=Path, help="run folder, with its results.jsonl")
    parser.add_argument("--out", type=Path, required=True, help="folder to write to, ignored by git")
    parser.add_argument("--data", type=Path, default=Path("."), help="folder with menus/ and golden/")
    parser.add_argument("--model", choices=MODELS, default="sonnet")
    parser.add_argument("--repetition", type=int, default=1)
    options = parser.parse_args()

    out: Path = options.out.resolve()
    if not _ignored_by_git(out):
        print(f"error: git does not ignore {out}, so the menus could be committed", file=sys.stderr)
        return 1

    goldens = {golden.file: golden for golden in map(_read_golden, sorted((options.data / "golden").glob("*.json")))}
    (out / "menus").mkdir(parents=True, exist_ok=True)
    exported = 0
    for line in (options.run / "results.jsonl").read_text(encoding="utf-8").splitlines():
        result = json.loads(line)
        wanted = result["model"] == MODELS[options.model] and result["repetition"] == options.repetition
        if not wanted or result["extraction"] is None:
            continue
        source = options.data / "menus" / result["file"]
        menu = {
            "id": source.stem,
            "run": f"{options.run.name}-{options.model}-{options.repetition}",
            "businessName": source.stem.replace("-", " ").replace("_", " ").title(),
            "source": _source(source, out),
            **_products(Extraction.model_validate(result["extraction"]), goldens.get(result["file"])),
        }
        (out / f"{source.stem}.json").write_text(json.dumps(menu, ensure_ascii=False, indent=1), encoding="utf-8")
        exported += 1
        doubtful = sum(bool(product["doubts"]) for product in menu["products"])
        print(f"{result['file']}: {len(menu['products'])} products, {doubtful} with doubts")
    if not exported:
        print(f"error: {options.run} has no answer of {options.model}, repetition {options.repetition}", file=sys.stderr)
        return 1
    return 0


def _ignored_by_git(path: Path) -> bool:
    parent = next(folder for folder in path.parents if folder.exists())
    # The trailing slash matters: a rule that ends in "/" only matches folders, and this one may not exist yet.
    return subprocess.run(["git", "-C", str(parent), "check-ignore", "-q", f"{path}/"]).returncode == 0


def _read_golden(path: Path) -> GoldenMenu:
    return GoldenMenu.model_validate_json(path.read_text(encoding="utf-8"))


def _source(source: Path, out: Path) -> dict[str, str]:
    media_type = MEDIA_TYPES[source.suffix.lower()]
    if media_type == "text/plain":
        return {"kind": "text", "text": source.read_text(encoding="utf-8")}
    file = f"{source.stem}{source.suffix.lower()}"
    shutil.copyfile(source, out / "menus" / file)
    return {"kind": "pdf" if media_type == "application/pdf" else "image", "file": file}


def _products(extraction: Extraction, golden: GoldenMenu | None) -> dict[str, Any]:
    items = extraction.items
    halves = half_names(items)
    return {
        "currency": extraction.currency or "COP",
        "products": [
            {"id": f"p{index}", **_fields(item), "priceText": item.price_text, "doubts": _doubts(item, halves)}
            for index, item in enumerate(items)
        ],
        "golden": golden and [
            {"id": f"g{index}", **_fields(item), "soldOut": False} for index, item in enumerate(golden.items)
        ],
    }


def _fields(item: Item) -> dict[str, Any]:
    return {key: getattr(item, key) for key in ("category", "name", "variant", "price", "description")}


def _doubts(item: Item, halves: list[Item]) -> list[str]:
    if any(item is half for half in halves):
        return ["half_name"]
    return ["missing_price"] if item.price is None else price_warnings(item)


if __name__ == "__main__":
    sys.exit(main())
