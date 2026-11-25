"""Turns the saved answers of a run and the current labels into a report. It never calls a model."""

import json
import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from catalog_lab.extract import cost_usd
from catalog_lab.schema import Extraction, GoldenMenu
from catalog_lab.score import MenuScore, normalize, price_warnings, score_menu

EMPTY = Extraction(is_menu=False, currency=None, categories=[])


@dataclass
class ModelResult:
    model: str
    scores: list[tuple[int, MenuScore]] = field(default_factory=list)  # (repetition, score)
    answers: dict[str, list[frozenset]] = field(default_factory=lambda: defaultdict(list))
    status: Counter = field(default_factory=Counter)
    errors: int = 0
    unlabelled: int = 0
    cost: float = 0.0
    seconds: list[float] = field(default_factory=list)

    # Traps have their own metric. A file that is not a menu has no products to count in the others.
    @property
    def regular(self) -> list[MenuScore]:
        return [score for _, score in self.scores if score.golden.trap is None]

    @property
    def traps(self) -> list[MenuScore]:
        return [score for _, score in self.scores if score.golden.trap is not None]

    @property
    def incomplete(self) -> int:
        return self.errors + self.status["truncated"] + self.unlabelled


def load_rows(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def collect(rows: list[dict[str, Any]], errors: list[dict[str, Any]], golden: dict[str, GoldenMenu]) -> list[ModelResult]:
    results: dict[str, ModelResult] = {}
    for row in errors:
        results.setdefault(row["model"], ModelResult(row["model"])).errors += 1
    for row in rows:
        result = results.setdefault(row["model"], ModelResult(row["model"]))
        result.status[row["status"]] += 1
        result.cost += cost_usd(row["model"], row["input_tokens"], row["output_tokens"])
        result.seconds.append(row["seconds"])
        if row["status"] == "truncated":
            continue  # A cut-off answer is counted as incomplete, never scored as wrong.
        if row["file"] not in golden:
            result.unlabelled += 1
            continue
        # Runs before extract-v3 have no currency: their prompt only knew pesos.
        extraction = Extraction.model_validate({"currency": "COP"} | row["extraction"]) if row["extraction"] else EMPTY
        result.scores.append((row["repetition"], score_menu(golden[row["file"]], extraction)))
        result.answers[row["file"]].append(frozenset(Counter(
            (p.currency, *normalize(p.category or ""), None, *sorted(normalize(f"{p.name} {p.variant or ''}")), p.price) for p in extraction.items
        ).items()))
    return sorted(results.values(), key=lambda result: result.model)


def wilson(successes: int, total: int, z: float = 1.96) -> tuple[float, float] | None:
    """95% interval of a proportion."""
    if total == 0:
        return None
    rate = successes / total
    centre = (rate + z * z / (2 * total)) / (1 + z * z / total)
    margin = z / (1 + z * z / total) * math.sqrt(rate * (1 - rate) / total + z * z / (4 * total * total))
    return max(0.0, centre - margin), min(1.0, centre + margin)


@dataclass(frozen=True)
class Metrics:
    price_hits: int
    price_total: int
    coverage_hits: int
    coverage_total: int
    name_hits: int
    name_total: int
    category_hits: int
    category_total: int
    category_created: int
    halves: int
    guessed: int
    wrong: int
    wrong_flagged: int
    missing: int
    false_alarms: int
    invented: int
    invented_descriptions: int


def measure(scores: list[MenuScore]) -> Metrics:
    pairs = [pair for score in scores for pair in score.pairs]
    outcomes = Counter(pair.price for pair in pairs)
    categories = Counter(pair.category for pair in pairs)
    return Metrics(
        price_hits=outcomes["correct"],
        price_total=outcomes["correct"] + outcomes["wrong"] + outcomes["missing"],
        coverage_hits=len(pairs),
        coverage_total=len(pairs) + sum(len(score.missed) for score in scores),
        name_hits=sum(pair.name_ok for pair in pairs),
        name_total=len(pairs),
        category_hits=categories["correct"],
        category_total=categories["correct"] + categories["wrong"],
        category_created=categories["created"],
        halves=sum(len(score.halves) for score in scores),
        guessed=outcomes["guessed"],
        wrong=outcomes["wrong"],
        wrong_flagged=sum(pair.flagged for pair in pairs if pair.price in ("wrong", "guessed")),
        missing=outcomes["missing"],
        false_alarms=sum(pair.flagged for pair in pairs if pair.price == "correct"),
        invented=sum(len(score.invented) for score in scores),
        invented_descriptions=sum(pair.invented_description for pair in pairs),
    )


def gates(result: ModelResult) -> list[tuple[str, str, bool]]:
    """The goals agreed before measuring. A metric with no data does not pass."""
    metrics = measure(result.regular)
    currencies = [score.currency_ok for score in result.regular if score.has_currency]
    traps_passed = sum(score.clean for score in result.traps)
    return [
        ("Price exact >= 99%", _rate(metrics.price_hits, metrics.price_total), _at_least(metrics.price_hits, metrics.price_total, 0.99)),
        ("Guessed prices = 0", str(metrics.guessed), metrics.guessed == 0 and metrics.name_total > 0),
        ("Coverage >= 95%", _rate(metrics.coverage_hits, metrics.coverage_total), _at_least(metrics.coverage_hits, metrics.coverage_total, 0.95)),
        ("Invented products = 0", str(metrics.invented), metrics.invented == 0 and metrics.coverage_total > 0),
        ("Name and variant >= 95%", _rate(metrics.name_hits, metrics.name_total), _at_least(metrics.name_hits, metrics.name_total, 0.95)),
        ("Category >= 95%", _rate(metrics.category_hits, metrics.category_total), _at_least(metrics.category_hits, metrics.category_total, 0.95)),
        ("Currency: all", _rate(sum(currencies), len(currencies)), all(currencies) and bool(currencies)),
        ("Traps: all", _rate(traps_passed, len(result.traps)), traps_passed == len(result.traps) > 0),
    ]


def render(results: list[ModelResult], via: str = "api") -> str:
    return "\n".join(line for result in results for line in _render_model(result, via))


def _render_model(result: ModelResult, via: str) -> list[str]:
    metrics = measure(result.regular)
    checks = gates(result)
    passed = all(ok for _, _, ok in checks)
    verdict = "INCOMPLETE" if result.incomplete else ("PASS" if passed else "FAIL")
    lines = [f"== {result.model}: {verdict} =="]
    lines += [f"  {'ok  ' if ok else 'FAIL'} {name:<26} {value}" for name, value, ok in checks]

    repetitions = sorted({repetition for repetition, _ in result.scores})
    if repetitions and metrics.price_total:
        first = measure([s for r, s in result.scores if r == repetitions[0] and s.golden.trap is None])
        interval = wilson(first.price_hits, first.price_total)
        by_repetition = [measure([s for r, s in result.scores if r == rep and s.golden.trap is None]) for rep in repetitions]
        lines.append("  price per repetition: " + ", ".join(_rate(m.price_hits, m.price_total) for m in by_repetition))
        if interval:
            # One repetition only: repeating a file does not add new evidence about other menus. Still
            # optimistic, since the errors of one menu tend to come together.
            lines.append(f"  price, 95% interval from one repetition: {interval[0]:.1%} to {interval[1]:.1%}")
        unstable = sorted(file for file, answers in result.answers.items() if len(set(answers)) > 1)
        if len(repetitions) > 1:
            lines.append(f"  files that changed between repetitions: {len(unstable)} of {len(result.answers)} {unstable or ''}".rstrip())

    lines.append(
        f"  wrong prices {metrics.wrong}, missing prices {metrics.missing}; wrong or guessed that code flagged "
        f"{metrics.wrong_flagged}; correct but flagged {metrics.false_alarms}; "
        f"invented descriptions {metrics.invented_descriptions}"
    )
    lines.append(f"  possible half names {metrics.halves}; categories created where the menu has none {metrics.category_created}")
    for kind in ("pdf", "flyer", "photo", "text"):
        part = measure([score for score in result.regular if score.golden.kind == kind])
        if part.coverage_total:
            lines.append(f"  {kind:<6} price {_rate(part.price_hits, part.price_total)}, coverage {_rate(part.coverage_hits, part.coverage_total)}")

    calls = sum(result.status.values())
    mean = sum(result.seconds) / len(result.seconds) if result.seconds else 0.0
    cost = f"US${result.cost:.4f}" + (" at API prices, not billed" if via == "claude-code" else "")
    lines.append(f"  calls {calls} via {via}, {cost}, mean {mean:.1f} s (retries included), {dict(result.status)}")
    if result.incomplete:
        lines.append(f"  not scored: {result.errors} failed, {result.status['truncated']} truncated, {result.unlabelled} without a label")

    for repetition, score in result.scores:
        for problem in _problems(score):
            lines.append(f"    [{score.golden.file} #{repetition}] {problem}")
    lines.append("")
    return lines


def _problems(score: MenuScore) -> list[str]:
    found = [] if score.is_menu_ok else [f"is_menu should be {score.golden.is_menu}"]
    if not score.currency_ok:
        found.append(f"currency should be {score.golden.currency}, got {score.currency}")
    for pair in score.pairs:
        if pair.price in ("wrong", "missing", "guessed"):
            warnings = ",".join(price_warnings(pair.extracted)) or "no warning"
            found.append(
                f"{pair.price} price: {pair.golden}: expected {pair.golden.price}, "
                f"got {pair.extracted.price} from {pair.extracted.price_text!r} ({warnings})"
            )
        if not pair.name_ok:
            found.append(f"name: {pair.golden} -> {pair.extracted.name} / {pair.extracted.variant}")
        if pair.category == "wrong":
            found.append(f"category: {pair.golden}: got {pair.extracted.category}")
    found += [f"possible half name: {item}" for item in score.halves]
    found += [f"missed: {item}" for item in score.missed]
    found += [f"invented: {item} at {item.price}" for item in score.invented]
    return found


def _rate(hits: int, total: int) -> str:
    return f"{hits / total:.1%} ({hits}/{total})" if total else "n/a"


def _at_least(hits: int, total: int, goal: float) -> bool:
    return total > 0 and hits / total >= goal
