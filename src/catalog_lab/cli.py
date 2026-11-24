"""catalog-lab check | run | report. Only `run --yes` calls a model, and costs money or spends a plan's limits."""

import argparse
import json
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from catalog_lab import claude_code
from catalog_lab.claude_code import ClaudeCodeUnavailable, make_claude_code_call
from catalog_lab.dataset import Case, doubts, load_cases
from catalog_lab.extract import MODELS, AttemptFailed, CallModel, cost_usd, extract, make_client_call
from catalog_lab.prompt import PROMPT_VERSION
from catalog_lab.report import collect, gates, load_rows, render
from catalog_lab.schema import Category, Extraction, Product

# Only for the estimate shown before a run. The real cost comes from the tokens of each answer.
ASSUMED_INPUT_TOKENS = 5_000
ASSUMED_OUTPUT_TOKENS = 3_000

CALLS: dict[str, Callable[[], CallModel]] = {"api": make_client_call, "claude-code": make_claude_code_call}


def main(argv: list[str] | None = None, calls: dict[str, Callable[[], CallModel]] = CALLS) -> int:
    parser = argparse.ArgumentParser(prog="catalog-lab", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    check = commands.add_parser("check", help="validate the menus, the labels, and the scorer; no calls")
    run = commands.add_parser("run", help="extract every menu with each model; needs --yes")
    report = commands.add_parser("report", help="score a saved run again with the current labels; no calls")
    for command in (check, run, report):
        command.add_argument("--data", type=Path, default=Path("."), help="folder with menus/ and golden/")
    run.add_argument("--via", default="api", choices=list(CALLS),
                     help="api: billed to ANTHROPIC_API_KEY; claude-code: spends the limits of your Claude plan")
    run.add_argument("--models", default="haiku", help=f"comma-separated: {', '.join(MODELS)}")
    run.add_argument("--repeat", type=int, default=1)
    run.add_argument("--effort", default="medium", choices=["low", "medium", "high"])
    run.add_argument("--max-usd", type=float, default=10.0, help="stop once the run has cost this much, at API prices")
    run.add_argument("--yes", action="store_true", help="really call the API")
    run.add_argument("--runs", type=Path, default=Path("runs"))
    report.add_argument("run_dir", type=Path)

    args = parser.parse_args(argv)
    cases, problems = load_cases(args.data)
    if args.command == "report":
        return _report(args.run_dir, cases)
    for problem in problems:
        print(f"problem: {problem}")
    if problems or not cases:
        print(f"{len(cases)} labelled menus, {len(problems)} problems. Fix them first." if problems else "No labelled menus yet.")
        return 1
    if args.command == "check":
        return _check(cases)
    return _run(args, cases, calls[args.via])


def _check(cases: list[Case]) -> int:
    """Scores the labels themselves (must be perfect) and an empty answer (must fail)."""
    golden = {case.golden.file: case.golden for case in cases}
    oracle = collect([_fake_row(case, _as_extraction(case)) for case in cases], [], golden)[0]
    empty = collect([_fake_row(case, Extraction(is_menu=False, currency=None, categories=[])) for case in cases], [], golden)[0]

    # A gate with no data (for example, no traps yet) cannot pass, so only gates with data count here.
    oracle_ok = all(ok for _, value, ok in gates(oracle) if value != "n/a")
    empty_fails = not all(ok for _, _, ok in gates(empty))
    for name, value, _ in gates(oracle):
        if value == "n/a":
            print(f"note: no data for {name!r}")
    if plain := [case.golden.file for case in cases if case.golden.products and not case.golden.categories]:
        print(f"note: no categories in {', '.join(plain)}. Right only if those menus have no headings")
    for case in cases:
        for doubt in doubts(case.golden):
            print(f"note: {case.golden.file}: {doubt}")
    products = sum(len(case.golden.items) for case in cases)
    print(f"{len(cases)} menus, {products} products. Scorer: the labels {'pass' if oracle_ok else 'FAIL'}, "
          f"an empty answer {'fails' if empty_fails else 'PASSES'}.")
    return 0 if oracle_ok and empty_fails else 1


def _as_extraction(case: Case) -> Extraction:
    categories = [
        Category(name=item.category, products=[Product(
            name=item.name, variant=item.variant, description=item.description, price=item.price,
            price_text=None if item.price is None else str(item.price),
        )])
        for item in case.golden.items
    ]
    return Extraction(is_menu=case.golden.is_menu, currency=case.golden.currency, categories=categories)


def _fake_row(case: Case, extraction: Extraction) -> dict:
    return {
        "model": MODELS["haiku"], "file": case.golden.file, "repetition": 1, "status": "ok",
        "input_tokens": 0, "output_tokens": 0, "seconds": 0.0, "extraction": extraction.model_dump(),
    }


def _run(args: argparse.Namespace, cases: list[Case], make_call: Callable[[], CallModel]) -> int:
    names = [name.strip() for name in args.models.split(",")]
    if unknown := [name for name in names if name not in MODELS]:
        print(f"Unknown models: {', '.join(unknown)}. Use {', '.join(MODELS)}.")
        return 2
    if args.repeat < 1:
        print("--repeat must be 1 or more.")
        return 2

    models = [MODELS[name] for name in names]
    per_model = len(cases) * args.repeat
    estimate = sum(cost_usd(model, ASSUMED_INPUT_TOKENS, ASSUMED_OUTPUT_TOKENS) * per_model for model in models)
    print(f"{len(cases)} menus x {args.repeat} x {len(models)} models = {per_model * len(models)} calls, about "
          f"US${estimate:.2f} if a menu takes {ASSUMED_INPUT_TOKENS} input and {ASSUMED_OUTPUT_TOKENS} output tokens. "
          f"Stops at US${args.max_usd:.2f}.")
    if args.via == "claude-code":
        print("Those are API prices, only to compare: through Claude Code the run spends the limits of your Claude plan.")
    else:
        print("It is billed to your API key, not to a Claude plan.")
    if not args.yes:
        print("Nothing was sent. Add --yes to run it.")
        return 0

    import anthropic

    call_model = make_call()
    run_dir = args.runs / datetime.now().strftime("%Y-%m-%dT%H-%M-%S")
    run_dir.mkdir(parents=True)
    manifest = {
        "via": args.via, "client": claude_code.version() if args.via == "claude-code" else f"anthropic {anthropic.__version__}",
        "models": models, "repeat": args.repeat, "effort": args.effort, "prompt_version": PROMPT_VERSION,
        "files": [case.golden.file for case in cases],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    fatal = (anthropic.AuthenticationError, anthropic.PermissionDeniedError, anthropic.NotFoundError)
    spent = 0.0
    # One repetition of everything before the next, so a run that stops early still compares all models.
    for repetition in range(1, args.repeat + 1):
        for case in cases:
            for model in models:
                if spent >= args.max_usd:
                    print(f"Stopped: US${spent:.2f} spent. {run_dir} holds what was done.")
                    return _report(run_dir, cases) or 1
                key = {"model": model, "file": case.golden.file, "repetition": repetition}
                try:
                    attempt = extract(case, model, args.effort, call_model)
                except ClaudeCodeUnavailable as error:
                    print(f"Stopped: {error} ({run_dir})")
                    return _report(run_dir, cases) or 1
                except fatal as error:
                    print(f"Stopped: {error}")
                    return 1
                except TypeError as error:
                    # How the SDK reports that it found no credentials at all.
                    if "authentication" not in str(error):
                        raise
                    print("Stopped: no Anthropic credentials. Set ANTHROPIC_API_KEY in this shell.")
                    return 1
                except (AttemptFailed, anthropic.AnthropicError) as error:
                    # Not a wrong answer: it goes to its own file and the model is reported as incomplete.
                    if isinstance(error, AttemptFailed):
                        spent += cost_usd(model, error.input_tokens, error.output_tokens)
                    _append(run_dir / "errors.jsonl", key | {"error": f"{type(error).__name__}: {error}"})
                    print(f"failed     {model} {case.golden.file} #{repetition}: {type(error).__name__}")
                    continue
                spent += cost_usd(model, attempt.input_tokens, attempt.output_tokens)
                extraction = attempt.extraction.model_dump() if attempt.extraction else None
                _append(run_dir / "results.jsonl", key | vars(attempt) | {"extraction": extraction})
                print(f"{attempt.status:<10} {model} {case.golden.file} #{repetition} {attempt.seconds} s  US${spent:.3f}")
    return _report(run_dir, cases)


def _append(path: Path, row: dict) -> None:
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(row, ensure_ascii=False) + "\n")


def _report(run_dir: Path, cases: list[Case]) -> int:
    rows, errors = load_rows(run_dir / "results.jsonl"), load_rows(run_dir / "errors.jsonl")
    if not rows and not errors:
        print(f"No answers in {run_dir}.")
        return 1
    manifest = run_dir / "manifest.json"
    via = json.loads(manifest.read_text(encoding="utf-8"))["via"] if manifest.exists() else "api"
    text = render(collect(rows, errors, {case.golden.file: case.golden for case in cases}), via)
    (run_dir / "report.txt").write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
