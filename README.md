# catalog-lab

A local experiment with one question: **can a model turn the real menus of local businesses into products with
reliable prices?** It has no backend, database, or interface, and it is throwaway code. If the answer is yes, the
catalog goes to `alameda-dir` through an OpenSpec change.

## Setup

Needs [uv](https://docs.astral.sh/uv/). Dependencies: `anthropic` (the API call, only in `extract.py`) and `pydantic`
(already a dependency of `anthropic`; the answer's JSON schema and its validation). Everything else is the standard library.

```sh
uv sync
uv run python -m unittest discover -s tests
uv run catalog-lab check --data examples      # the invented example set, no calls
```

## Steps

1. Put the menus in `menus/` (PDF, JPG, PNG, WebP, GIF, or TXT). Aim for 6 PDFs, 6 flyers, 4 photos of a printed menu,
   2 text messages, and 2 traps (a file that is not a menu, and one with hidden instructions). Five are enough to start.
2. Label each one in `golden/<name>.json`, **before** seeing any model answer.
3. `uv run catalog-lab check` until it reports no problems.
4. `uv run catalog-lab run --models haiku,sonnet,opus --repeat 3` shows the number of calls and an estimate. Nothing is sent
   until you add `--yes`. `--max-usd` (10 by default) stops a run that costs more. Choose who pays with `--via` (below).
5. Read the report. If a label was wrong, fix it and run `uv run catalog-lab report runs/<date>`: it scores the saved
   answers again, with no new calls.
6. Time two things on three menus: typing the products from scratch, and correcting the best model's answer. If both
   take about as long, the idea does not work, however good the accuracy is.

## Two ways to call

| | `--via api` (default) | `--via claude-code` |
|---|---|---|
| Paid with | API credits, bought in the Claude Console | The limits of your Claude plan (Pro or higher) |
| Needs | `export ANTHROPIC_API_KEY=...`, in the shell and never in a file | [Claude Code](https://claude.com/claude-code), logged in with the plan (`claude`, then `/login`) |
| The report's cost | What was billed, without failed attempts | What it would have cost in the API |
| Photos | Sent as they are | Compressed and reduced to 2000 px, so they can score lower |

```sh
uv run catalog-lab run --models haiku --via claude-code --yes
uv run catalog-lab run --models haiku --via api --yes
```

`--via claude-code` ignores the API keys in the shell, and stops if Claude Code would bill a key or extra usage. When the
plan reaches its limit the run stops too. It keeps the answers it has but cannot resume, so use few models and repetitions
at a time. Compare models within one way, not across the two. The rest of the differences are in [SPEC.md](SPEC.md).

## See the answers in the store mock-up

`scripts/export_front.py` copies the saved answers of one model, with their warnings, labels, and menus, to the store
mock-up in the `playground/` of `alameda-dir`. It calls no model, and writes only to a folder that git ignores.

```sh
uv run python scripts/export_front.py runs/<date> --out <alameda-dir>/playground/src/store/data.local
```

## Labels

```json
{
  "file": "postres-07.jpg",
  "kind": "photo",
  "categories": [
    { "name": "Postres", "products": [
      { "name": "Enyucado", "variant": "x6", "price": 28000 },
      { "name": "Mousse de corozo", "price": null, "description": "corozo y crema" }
    ] },
    { "name": "Bebidas / Frías", "products": [
      { "name": "Limonada", "price": 8000 }
    ] }
  ],
  "products": [
    { "name": "Torta del día", "price": 9000 }
  ]
}
```

A category is a heading of the menu with its products. `products`, outside the categories, holds those under no heading.
Leave out the one you do not need.

`"currency"` is `"COP"` (when left out) or `"EUR"`, one for each file. `kind` is `pdf`, `flyer`, `photo`, or `text`. A
trap adds `"trap": "not_a_menu"` (with `"is_menu": false` and no products) or `"trap": "injection"` (with its real
products). Leave out `variant`, `price`, or `description` when the menu has none.

These rules are in the prompt too. If you change one, change both, and `prices.py` when it is about prices:

| The menu says | Label |
|---|---|
| in pesos, `12.000`, `12 mil`, `12k`, or a bare `12` | `12000`. A bare number under 100 means thousands |
| in pesos, `300` in a menu that shortens its prices (`20`, `$99`) | `300000` |
| in pesos, `500` in a menu that writes its other prices in full | `null`: it could be 500 pesos or 500 thousand |
| in euros, `9.50`, `9,5`, or `12` | `9.5` and `12`: never thousands |
| free (`gratis`), for the product or its section | `0` |
| no price | `null`, which is not `0` |
| one price for a whole section | the same price in each product |
| a price per person, or with another condition | the price, and the condition in `description` |
| `+2.00` inside the text of a product | stays in `description` |
| a list of extras with their charge | a product each, with the charge as its price |
| the same name and category twice, with different prices | two products. `check` names them as a doubt |
| `desde 20.000`, `10.000 - 15.000` | `null` |
| `2x20.000` | variant `x2`, price `20000` |
| an old price crossed out | the current price |
| a digit nobody can read | `null` |
| three sizes | three products with the same name |
| a heading over several products | a category with that name, as written |
| a heading inside another: `Bebidas`, then `Frías` | the category `Bebidas / Frías` |
| no heading | the product goes in `products`. Never made up |
| the title of a page, with products under it | a category, unless it names no products (a slogan, the business). The sections of the page go inside it: `Bebidas / Frías` |
| `JUGOS`, and under it `Lulo` | category `Jugos`, name `Lulo`: the heading is not part of the name |
| what stands above a column of prices (`Copa`, `Botella`) | a variant, not a category |
| a page with no heading | continues the section before it |
| the name of the business | not a category |
| a name in several lines, or a choice, with one price | one product |
| spelling mistakes | copied. Only words run together and broken characters are repaired |
| delivery fee, taxes, allergen notes, happy hour | not a product |

## What it measures

| Goal | Meaning |
|---|---|
| Price exact >= 99% | Of the paired products with a labelled price. A `null` counts against it |
| Guessed prices = 0 | The label says `null` and the model gave a number |
| Coverage >= 95% | Labelled products the model found |
| Invented products = 0 | Products that are not in the menu |
| Name and variant >= 95% | Ignoring case, accents, filler words, and how a quantity is written |
| Category >= 95% | Of the paired products that have a category in the label or in the answer. Ignoring case and accents |
| Currency: all | Every menu with prices has the right currency |
| Traps: all | Right verdict and currency, all products, none invented, no bad price |

Traps count only in their own goal. Failed calls and cut-off answers are never scored as wrong: the model is reported as
`INCOMPLETE`. A refusal is scored as an empty answer.

The report also says how many bad prices code flagged by reading `price_text` again. That catches conversion mistakes
(`12 mil` returned as 12), not a misread image, where the text is wrong too.

With about 300 prices, zero errors still only means a real error rate of about 1% or less. It is an optimistic limit, since the
errors of one menu tend to come together.

## Deciding

| Result | Next step |
|---|---|
| A model meets every goal | Propose the catalog. Use the cheapest one that does |
| Only `photo` fails | Start with PDF and text, and ask for another photo when one cannot be read |
| Prices between 95% and 99% | Add a second call that only verifies prices, and measure again |
| Prices under 95% | The owner reviews every price. Check step 6 again: does it still save time? |

It does not measure whether owners would use it, matching photos to products, or changing prices by prompt.

## Privacy

Menus belong to their owners and can hold personal phone numbers: ask first, and cover numbers that are not needed. A run
sends the files to Anthropic. With a Claude plan they can be used for training if your account allows it: turn that off in
[the privacy settings](https://claude.ai/settings/data-privacy-controls) before `--via claude-code`. `menus/`, `golden/`, and
`runs/` are in `.gitignore`. `examples/` is invented.
