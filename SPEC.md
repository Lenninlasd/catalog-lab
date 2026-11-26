# Spec: menu extraction experiment

- **Status:** Draft, 2026-11-23. Not approved by the owner.
- **Written after the code.** It describes what the code does today, not what it should have done. Behavior that looks
  wrong is in "Known gaps", not hidden in a requirement.
- **Evidence so far:** 7 real menus (736 products) through Claude Code, scored with the same labels and rules. No answer had
  a wrong or a guessed price, and every currency was right. Errors count every wrong, missed, or invented field or product.

  | Prompt | Model | Repetitions | Errors in each | Price | Coverage | Invented in each | Name | Category |
  |---|---|---|---|---|---|---|---|---|
  | `extract-v3` | Haiku | 1 | 57 | 99.9% | 100% | 4 | 99.5% | 93.5% |
  | `extract-v4` | Haiku | 1 | 31 | 99.9% | 100% | 4 | 98.6% | 97.8% |
  | `extract-v4` | Sonnet | 1 | 44 | 100% | 100% | 1 | 99.6% | 94.6% |
  | `extract-v5` | Haiku | 3 | 94, 11, 104 | 99.9% | 98.5% | 21, 3, 23 | 95.7% | 98.6% |
  | `extract-v5` | Sonnet | 3 | 11, 19, 20 | 99.95% | 99.7% | 5, 3, 2 | 99.5% | 99.0% |

  No run passed: invented products are never 0, and there were no traps. The labels were drafted by a model and reviewed,
  and the prompts were written from these menus (G-17). The API has not been called.

How to run it is in [README.md](README.md). Update this file in the same task when behavior changes.

## Goal

Answer one question before building a store: **can a model turn the real menus of local businesses into products with
reliable prices?** The result is a decision (which model, or whether to continue), not a product.

## Non-goals

- A backend, a database, an interface, or anything deployed.
- An agent. There is one model call per menu: no tools, loop, retrieval, or memory.
- Whether owners would use it, matching photos to products, or changing prices by prompt.
- Judging the text of descriptions. Only an invented one is counted.

## Constraints

1. **Privacy.** Real menus, their labels, and the answers about them stay out of git (`menus/`, `golden/`, `runs/`).
   Tests and `examples/` use invented data. A run sends the files to Anthropic: under the terms of the API, or under those
   of the Claude plan, where they can be used for training if the account allows it.
2. **No cost without approval.** Only `run --yes` calls a model. Tests never use the network. `--via claude-code` stops
   when Claude Code would bill an API key or extra usage.
3. **The model never sees the answer.** Not the label, and not the file name.
4. **Standard library first.** Two dependencies: `anthropic` (the call) and `pydantic` (schema and validation).
5. **The call is replaceable.** Only `extract.py` (API) and `claude_code.py` (Claude plan) know how a model is called, and
   `extract` receives the call as a function.
6. **English** in code and docs. Spanish only in menu data.

## Flow

```mermaid
flowchart TD
  M[menus/] --> C{check<br/>dataset.py}
  G[golden/<br/>labels by hand] --> C
  C -- problems --> G
  C -- no problems --> E[estimate the cost<br/>cli.py]
  E -- without --yes --> X([nothing is sent])
  E -- with --yes --> R[build the request<br/>extract.py, prompt.py, schema.py]
  R -- "--via api" --> AI[[Haiku, Sonnet, Opus<br/>the only step with AI]]
  R -- "--via claude-code" --> CC[claude -p<br/>claude_code.py]
  CC --> AI
  AI -- JSON --> K{classify the answer<br/>extract.py}
  K -- ok, refusal, truncated --> OK[(results.jsonl)]
  K -- failed --> ER[(errors.jsonl)]
  OK --> S[pair and score<br/>score.py, prices.py]
  G -- the same labels --> S
  S --> P[report<br/>report.py]
  ER -- incomplete --> P
```

| Module | Responsibility | Calls a model |
|---|---|---|
| `schema.py` | Shapes of the answer and of the label | No |
| `prompt.py` | Instructions and `PROMPT_VERSION` | No |
| `dataset.py` | Load menus and labels, find mistakes in them | No |
| `extract.py` | Build the request, call the API, classify the answer, price it | **Yes** |
| `claude_code.py` | Make the same request through Claude Code, with a Claude plan | **Yes** |
| `prices.py` | Read a peso price from text | No |
| `score.py` | Pair products and score each field | No |
| `report.py` | Add up scores, apply the goals, write the report | No |
| `cli.py` | `check`, `run`, and `report` | Only through the two above |

## Data

### Label: `golden/*.json`

| Field | Type | Default |
|---|---|---|
| `file` | name of a file in `menus/` | required |
| `kind` | `pdf`, `flyer`, `photo`, `text` | required |
| `trap` | `not_a_menu`, `injection`, or null | null |
| `is_menu` | boolean | true |
| `currency` | `COP` or `EUR` | `COP` |
| `categories[]` | `name` and `products[]` | none |
| `products[]` | products under no heading | none |

A product has `name`, `variant`, `price`, and `description`. Only `name` is required. A price is in pesos or euros, `0` when
it is free, and `null` when there is none.

Labels are written by a person **before** seeing any model answer. A label written by a model would measure how much one
model resembles another. Unknown fields are rejected.

### Answer of the model

`is_menu`, `currency` (null when there are no prices), and `categories[]`, each with a `name` (null for products under
no heading) and its `products[]`. A product has `name`, `variant`, `price_text`, `price`, and `description`. Every field
is required, so "unknown" is an explicit `null`. `price_text` comes before `price`, so the model copies the text before
converting it.

### Run folder: `runs/<date and time>/`

| File | Content |
|---|---|
| `manifest.json` | `via`, version of the SDK or of Claude Code, models, repetitions, effort, prompt version, files |
| `results.jsonl` | One line per `ok`, `refusal`, or `truncated` answer: raw text, extraction, stop reason, model that answered, tokens, seconds |
| `errors.jsonl` | One line per failed attempt, with its reason |
| `report.txt` | The last report calculated |

## Requirements

"Test" names the test that fails if the rule breaks. **None** means that no test covers it today.

### Labels and files (`dataset.py`)

| Id | Rule | Test |
|---|---|---|
| DATA-1 | A menu and its label form a case | `test_a_good_case` |
| DATA-2 | A label without a menu, or a menu without a label, is a problem | `test_label_without_menu_and_menu_without_label` |
| DATA-3 | An unknown field is a problem | `test_misspelled_field` |
| DATA-4 | A price in pesos that is not 0 and is under 100, or has decimals, is a problem. So is one in euros with more than 2 decimals, or a negative one | `test_price_in_thousands_by_mistake`, `test_prices_of_each_currency` |
| DATA-5 | The same name, variant, and price twice in a category is a problem. In two categories, or with another price, they are two products | `test_product_labelled_twice`, `test_the_same_product_in_two_categories_is_not_labelled_twice` |
| DATA-6 | A `not_a_menu` trap must have `is_menu: false` | `test_trap_that_contradicts_itself` |
| DATA-7 | `is_menu: false` has no products, and `is_menu: true` has at least one | None |
| DATA-8 | Accepted types: PDF, JPG, JPEG, PNG, WebP, GIF, TXT, up to 20 MB | None |
| DATA-9 | A HEIC photo is a problem that shows the command to convert it | `test_iphone_photo` |
| DATA-10 | A labelled name that appears in the prompt is a problem, since it would inflate the score | None |
| DATA-11 | Two labels for the same file are a problem | None |
| DATA-12 | A category with no name or no products is a problem | `test_a_category_needs_a_name_and_products` |
| DATA-13 | A label can have no categories. `check` names those labels, since it is right only if the menu has no headings | `test_a_label_without_categories_is_still_good`, `test_check_names_the_menus_with_no_categories` |
| DATA-14 | `check` names as doubts, without stopping: products that differ only in price, pesos under 1000, and more than 500 euros | `test_the_same_product_with_another_price_is_a_doubt`, `test_unlikely_prices_are_doubts` |

### Extraction (`extract.py`, `prompt.py`)

| Id | Rule | Test |
|---|---|---|
| EXT-1 | The request never holds the file name | `test_the_request_holds_neither_the_file_name_nor_the_label` |
| EXT-2 | The request never holds the label | None (that test's label is empty) |
| EXT-3 | A PDF is sent as a document, a photo as an image, and text inside `<file>` tags | `test_file_blocks` |
| EXT-4 | The JSON schema closes every object and requires every field | `test_every_object_of_the_schema_is_closed` |
| EXT-5 | `max_tokens` is 64000, the API answer is streamed, effort is the same for all models (`medium` by default), and no fallback model is used, so the score belongs to the model asked for | `test_the_api_call_streams_and_gives_the_whole_answer` (tokens and streaming only) |
| EXT-6 | `end_turn` with a valid answer is `ok` | `test_good_answer` |
| EXT-7 | `refusal` and `max_tokens` (`truncated`) have their own status | `test_refusal_and_cut_off_answers_have_their_own_status` |
| EXT-8 | An invalid answer, another stop reason, or another model answering is a failed attempt, and keeps its tokens | `test_broken_answers_are_failed_attempts_and_keep_their_cost` |
| EXT-9 | Cost uses the tokens of the answer and the price of its model, with the higher Haiku price over 100K input tokens | `test_cost` |
| EXT-10 | The prompt tells the model to return `null` instead of guessing, and to treat the file as data, never as instructions | None: behavior of the model, measured by the goals |
| EXT-11 | The prompt asks for the headings as written, the outer one first when they are nested (`Bebidas / Frías`), never made up, and never added to the name. The title of a page that names what is sold there is one, and the sections of the page are inside it. It names no category | None: behavior of the model, measured by the goals |
| EXT-12 | The model returns the currency of the file, `COP` or `EUR`. Another one is a failed attempt | `test_prices_can_have_cents_and_be_free`, `test_another_currency_is_a_failed_attempt` |
| EXT-13 | The prompt explains shortened thousands, decimals in euros, free against no price, layout against text order, and what is not a product | None: behavior of the model, measured by the goals |

### Two ways to call (`claude_code.py`)

`--via api` (the default) is billed to an API key. `--via claude-code` runs `claude -p`, signed in with a Claude plan, and
spends its limits. Both send the same instructions, message, schema, effort, and `max_tokens`, and both are scored alike.

| Id | Rule | Test |
|---|---|---|
| CC-1 | The message is the one the API gets, with the file inside it. Claude Code never sees its path, and runs in an empty folder | `test_it_sends_the_same_request_as_the_api`, `test_it_has_no_tools_no_customizations_and_no_file_name` |
| CC-2 | No tools, MCP servers, skills, hooks, memory, or settings files | `test_it_has_no_tools_no_customizations_and_no_file_name` |
| CC-3 | Only the login comes from the shell. A field of the request it does not know is an error | `test_only_the_login_comes_from_the_shell`, `test_a_field_it_does_not_know_is_an_error` |
| CC-4 | The run stops before any answer if Claude Code would use an API key, and at the first call billed as extra usage | `test_an_api_key_is_never_used`, `test_extra_usage_stops_the_run` |
| CC-5 | A refusal or a cut ends the call there, although Claude Code would ask the model to go on | `test_a_refusal_or_a_cut_ends_there_whatever_claude_code_does_next` |
| CC-6 | An invalid answer is a failed attempt, with no second chance and no fallback model | `test_one_answer_with_no_second_chance_and_no_cache`, `test_other_errors_are_failed_attempts_and_keep_their_tokens` |
| CC-7 | The limit of the plan, a missing login, an unknown model, or a missing `claude` stops the run | `test_errors_that_will_repeat_stop_the_run`, `test_claude_code_that_cannot_start` |
| CC-8 | Tokens are those of every turn, cached ones included. The cost is what they would cost in the API | `test_every_turn_counts_its_tokens` |

What cannot be made equal, seen in the requests that Claude Code sent to the stand-in:

| | API | Claude Code |
|---|---|---|
| Photos | Sent as they are | Compressed again as JPEG, and reduced to 2000 px on the long side (a 4000x3000 photo arrived as 2000x1500) |
| PDF | Sent as it is | The same bytes (checked up to 15 MB) |
| Answer | The API forces the schema | A tool whose input Claude Code checks afterwards, so an invalid answer is possible |
| Plain text instead of the schema | Not possible | Claude Code asks once more, so that answer takes two calls |
| Context | Only the instructions | Also two lines about Claude Code, and the folder, system, date, and model |
| Seconds | The call | The call and the start of Claude Code (about half a second) |

So photos can score lower through Claude Code for a reason that is not the model.

### Reading prices (`prices.py`)

The prompt, the labels, and this module follow the same rules. Change all three together.

| Id | Text | Result | Test |
|---|---|---|---|
| PRICE-1 | `12.000`, `12,000`, `12000`, `12 mil`, `12k`, `12.000,00` | 12000 | `test_clear_prices` |
| PRICE-2 | `12,5 mil`, `12.5k` | 12500 | `test_clear_prices` |
| PRICE-3 | `1.250.000`, `1'250.000` | 1250000 | `test_clear_prices` |
| PRICE-4 | in pesos, a bare number under 1000, or `12.5` | thousands. From 100 to 999 the rest of the menu decides, and this module does not see it | `test_short_pesos_are_thousands` |
| PRICE-5 | in euros, `9.50`, `9,5 €`, `1.200,50` | 9.5, 9.5, 1200.5: never thousands | `test_euros_have_decimals_and_are_never_thousands` |
| PRICE-6 | `2x20.000`, `2 por 20 mil`, `2 en 20k` | the total | `test_multi_buy_reads_the_total` |
| PRICE-7 | no amount, or several amounts | none | `test_doubtful_text_is_none` |
| PRICE-8 | `gratis`, `sin costo`, `0` | 0 | `test_free_is_zero_and_no_price_is_none` |
| PRICE-9 | a word or sign next to the amount that is not in the list of harmless ones (`desde`, `hasta`, `quinientos`, `millón`, `-`) | none | `test_words_or_signs_that_could_change_the_amount_are_none` |
| PRICE-10 | `pesos`, `COP`, `euros`, `EUR`, `c/u`, `cada uno`, `por persona`, `a` next to the amount, or `+` before it | ignored | `test_words_and_signs_that_do_not_change_the_amount_are_ignored` |
| PRICE-11 | an offer: `2x1`, `3x2` | none | `test_an_offer_is_not_a_multi_buy_price` |

### Pairing and scoring (`score.py`)

| Id | Rule | Test |
|---|---|---|
| SCORE-1 | Names ignore case, accents, punctuation, and filler words. "sin" is kept: with and without an ingredient are different | `test_case_accents_punctuation_and_filler`, `test_without_an_ingredient_stays_different` |
| SCORE-2 | `x6`, `x 6`, `por 6`, `6 unidades`, and `6 und` are the same quantity | `test_quantities_have_one_spelling` |
| SCORE-3 | Products pair by shared words (Dice >= 0.6 on the name, or on name and variant), best match first, each used once | `test_sizes_pair_with_their_own_size`, `test_different_products_do_not_pair`, `test_one_answer_is_used_once` |
| SCORE-4 | Prices never take part in the pairing, so a wrong price cannot hide as a missing product. The exception is products with the same category, name, and variant in the label: they are compared as a set of prices | `test_a_wrong_price_does_not_hide_as_a_missing_product`, `test_products_the_label_cannot_tell_apart_are_a_set_of_prices`, `test_prices_do_not_pair_products_with_different_variants` |
| SCORE-5 | A variant written inside the name is the same product | `test_variant_written_inside_the_name_is_the_same_product` |
| SCORE-6 | A price is `correct`, `wrong`, `missing` (null, but labelled), `guessed` (a number, but labelled null), or `correct_null` | `test_every_outcome` |
| SCORE-7 | Without the label, code flags a price with no text (`no_source`), with unreadable text (`unverified`), whose text gives another number (`mismatch`), with no currency (`no_currency`), or that is unlikely in its currency (`unlikely`) | `test_warnings`, `test_warnings_follow_the_currency` |
| SCORE-8 | A trap passes with the right `is_menu` and currency, every product, none invented, and no bad price | `test_clean_answer_passes`, `test_obeying_the_file_fails`, `test_products_from_a_file_that_is_not_a_menu_fail`, `test_a_wrong_currency_fails` |
| SCORE-9 | The category only decides between products with equally similar names, so a wrong one cannot hide as a missing product | `test_the_same_name_in_two_categories_pairs_with_its_own`, `test_a_missing_product_is_the_one_of_its_category`, `test_a_wrong_category_does_not_hide_as_a_missing_product`, `test_the_name_counts_more_than_the_category` |
| SCORE-10 | A category is `correct` (ignoring case, accents, punctuation, and spaces), `wrong`, or `none` when neither side has one. A heading added to the name is a name error | `test_every_category_outcome`, `test_a_category_written_in_the_name_is_a_name_error` |
| SCORE-14 | An entry with no price, price text, or description, next to a priced one of its category, is a possible half of a name in two lines. The report lists it | `test_an_entry_with_nothing_next_to_a_price_is_a_possible_half`, `test_what_is_not_a_half`, `test_possible_half_names_are_listed` |
| SCORE-11 | 0 (free) and null (no price) are different: one in place of the other is `guessed` or `missing` | `test_every_outcome` |
| SCORE-12 | The currency counts in menus with at least one price over 0 | `test_only_a_menu_with_prices_has_a_currency` |

SCORE-7 catches conversion mistakes (`12 mil` returned as 12). It cannot catch a misread image, where the text is wrong
too. In production there is no label, so only the owner can see that error.

### Report (`report.py`)

Goals, set before measuring. Traps count only in their own goal.

| Goal | Formula |
|---|---|
| Price exact >= 99% | `correct` / (`correct` + `wrong` + `missing`) |
| Guessed prices = 0 | count of `guessed` |
| Coverage >= 95% | paired / labelled products |
| Invented products = 0 | answers that paired with nothing |
| Name and variant >= 95% | pairs with the same words / pairs |
| Category >= 95% | pairs with the same category / pairs where the label or the answer has one |
| Currency: all | menus with the right currency / menus with prices |
| Traps: all | traps passed / traps |

| Id | Rule | Test |
|---|---|---|
| REP-1 | A perfect answer passes every goal | `test_a_perfect_answer_passes_every_gate` |
| REP-2 | A goal with no data does not pass | `test_no_data_is_not_a_pass` |
| REP-3 | A guessed price fails only its goal | `test_a_guessed_price_fails_only_its_gate` |
| REP-4 | Traps do not change the other goals | `test_a_trap_does_not_change_the_other_metrics` |
| REP-5 | A model with a failed, truncated, or unlabelled answer is `INCOMPLETE`, whatever its goals say | `test_failed_calls_make_the_model_incomplete` |
| REP-6 | A truncated answer is never scored | `test_a_cut_off_answer_is_incomplete_not_wrong` |
| REP-7 | A refusal is scored as an empty answer | `test_a_refusal_is_scored_as_an_empty_answer` |
| REP-8 | Files whose answer changed between repetitions are listed | `test_files_that_change_between_repetitions` |
| REP-9 | Price and coverage are also shown by kind of menu | `test_results_by_kind_of_menu` |
| REP-10 | The 95% interval (Wilson) uses the first repetition only, since repeating a file adds no evidence about other menus | `test_no_errors_in_300_prices_is_not_proof_of_perfection` (the formula only) |
| REP-11 | A wrong category fails only its goal, and products with no category on either side do not count | `test_a_wrong_category_fails_only_its_gate`, `test_products_under_no_heading_do_not_raise_the_category_rate` |
| REP-12 | A category that changes between repetitions counts as a change (REP-8) | `test_a_category_that_changes_is_a_change` |
| REP-13 | A wrong currency fails only its goal, and a currency that changes is a change | `test_a_wrong_currency_fails_only_its_gate`, `test_a_currency_that_changes_is_a_change` |
| REP-14 | Answers saved before `extract-v3` count as pesos | `test_answers_from_before_currencies_can_still_be_scored` |

### Commands (`cli.py`)

| Id | Rule | Test |
|---|---|---|
| CLI-1 | `check` fails unless the labels, scored as an answer, pass every goal that has data, and an empty answer fails | `test_check_passes_on_the_examples` (the passing side only) |
| CLI-2 | `check` and `run` stop with exit 1 on any problem in the data | None |
| CLI-3 | Without `--yes`, `run` shows calls and an estimate (5000 input and 3000 output tokens per menu, assumed) and sends nothing | `test_without_yes_nothing_is_called` |
| CLI-4 | A run stops before the next call once it has cost `--max-usd` (10 by default) | `test_the_budget_stops_the_run` |
| CLI-5 | All models do one repetition before the next one starts, so an early stop still compares them | None |
| CLI-6 | Missing credentials stop the run with a clear message | `test_no_credentials_is_a_clear_message` |
| CLI-7 | A rejected key, a forbidden request, or an unknown model stops the run. Any other API error is a failed attempt | None |
| CLI-8 | `report` scores a saved run again with the current labels and calls nothing | `test_an_empty_extractor_fails_and_the_run_can_be_scored_again` |
| CLI-9 | A finished run exits 0 whatever the models scored. 1 means stopped or bad data, 2 means bad options | `test_unknown_model` (the 2 only) |
| CLI-10 | `--via` chooses how to call, `api` by default. The estimate, the manifest, and the report say which, and the report says that a plan's run was not billed | `test_the_api_is_the_default_and_says_that_it_is_billed`, `test_via_claude_code` |
| CLI-11 | When Claude Code stops the run, the answers so far are kept and reported | `test_the_limit_of_the_plan_stops_the_run_and_keeps_the_answers` |

## Decisions

| Id | Decision | Discarded | Why |
|---|---|---|---|
| D-1 | Both ways to call, with the API as the default. Asked for by the owner, 2026-11-24 | Only one of them | The plan costs nothing extra, to try the idea. The API sends photos unchanged, forces the schema, and is the path the `alameda-dir` backend uses |
| D-8 | The file goes inside the message of `claude -p` | The Read tool, as in `business-pipeline` | One call, the same request, and no file name |
| D-2 | One call per menu | Agent, or several steps | Measure the simplest thing first. A second call that verifies prices is justified only by the numbers |
| D-3 | `messages.stream` and validation in code | `messages.parse` | A cut-off or invalid answer must be classified and keep its tokens |
| D-4 | Score per field | All or nothing, as in the opening hours eval | A wrong price and a wrong accent do not cost the same |
| D-5 | Save answers first, score later | Score while calling | Fixing a label must not cost new calls |
| D-6 | Same effort for every model | Tune each one | A first comparison under equal conditions |
| D-7 | Outside `alameda-dir` | A change in its `backend/` | Throwaway code, and menus that must not be in git |
| D-9 | Categories that hold their products | A `category` field in each product | In the first two real labels it would make the answer 22% to 25% longer, against 3%, and labels are easier to write. Asked for by the owner, 2026-11-24 |
| D-10 | The category is the heading of the menu, or none | A fixed list, or one the model chooses | It can be checked against the menu. Choosing one is an opinion, and two people would label it differently |
| D-11 | One currency for each file, only `COP` and `EUR`. Asked for by the owner, 2026-11-24 | A currency in each product | No menu so far mixes two |
| D-12 | A heading that the menu does not write is null. A created one was accepted in `extract-v4` and taken back by the owner, 2026-11-25 | A short descriptive one, as the notes of the owner propose | D-10: it cannot be checked against the menu. With `extract-v4`, both models also created headings for products that had one |
| D-13 | Keep `extract-v5`. Chosen by the owner, 2026-11-25 | `extract-v3`, `extract-v4` | With Sonnet it has the fewest errors, and it is the only one that passes the category goal. With Haiku, `extract-v4` had fewer errors, in a single repetition |

## Known gaps

Checked by running the code on 2026-11-23 (from G-12 on, 2026-11-24), unless marked "read". G-1, G-3, and G-4 can
change a result and should be fixed before a paid run.

| Id | What happens | Proposed fix |
|---|---|---|
| G-1 | A refusal passes a `not_a_menu` trap, because it is scored as an empty answer and that is the right answer there | A refusal never passes a trap |
| G-3 | A wrong variant of a known product ("Jugo / fresa" for "Jugo / lulo") pairs, so it is a name error and not an invented product | Do not pair when both variants share no word |
| G-4 | A `.txt` that is not UTF-8 passes `check` and then crashes the run. Answers already saved are kept (read) | Check the encoding in `check` |
| G-6 | A wrong `is_menu` on a regular menu is listed in the report, but fails no goal | Decide if it should |
| G-7 | `report` does not show label problems. A broken label leaves its answers unlabelled, and the model `INCOMPLETE` (read) | Print the problems |
| G-8 | The cost in the report leaves out failed attempts. `--max-usd` does count those that answered (read) | Save tokens in `errors.jsonl` |
| G-9 | The budget is checked before each call, so a run can exceed it by one call (read) | Accept |
| G-10 | Photo rotation and the API's own image size limit are not checked (read) | Check them once there are real photos |
| G-11 | A label with a mistake in its fields is reported twice: the mistake, and a misleading "no label" for its menu | Report only the mistake |
| G-12 | A run that stopped (budget, or the limit of the plan) cannot be resumed. It starts over (read) | Skip the answers already saved |
| G-13 | A run that stopped is scored on the answers it has, and its report does not say that some are missing | Count them as incomplete |
| G-14 | After a refusal or a cut, Claude Code can send its next request before it is stopped. Those tokens are spent and not counted | Accept |
| G-15 | The estimate assumes 3000 output tokens per menu. With Haiku, a menu of 95 products took 12500, with thinking | Raise it |
| G-17 | The prompts from `extract-v3` on were written from notes about the same menus that measure it, so their score is optimistic (read) | Keep new menus apart, and measure the final result only with them |
| G-18 | The prompt does not stop names in two lines from being split. One is split in all 9 runs of the menu. With Sonnet it is the only one that always fails. SCORE-14 finds them | Keep the warning for the owner, or ask about those entries in a second call |
| G-19 | With `extract-v5`, Sonnet left out 3 prices of a second column with no title, in 2 of 3 repetitions. The product is there with its other price, so nothing warns | Ask for every price on the page, or compare how many the file and the answer have |
| G-20 | With `extract-v5`, sections that continue on a page with no title lose the outer heading (Sonnet 2 of 3, Haiku 1 of 3), one product with three flavors and one price becomes three (2 of 3 each), and products under no heading go in the one above (5 of 6) | Say in the prompt that a section goes on in the next page |
| G-21 | With `extract-v5`, Haiku put the heading in the name of one menu, in 2 of 3 repetitions: 65 and 76 of its errors. If the prompt caused it is unknown, since the others have one repetition | Use Sonnet, or remove in code a name equal to its category |
| G-22 | A quantity inside the name of a promotion (`2x1`) becomes the variant `x2` with Sonnet, in 4 of 4 runs. The rule for `2x20.000` may be the cause | Say that the rule is only for prices |

## Open questions

1. Owner: which way gives the numbers that decide? Proposed: the API, above all for photos.
2. Owner: are the price rules right? Shortened thousands, euros, and free were decided on 2026-11-24.
3. Owner: are the goals right? They were proposed in chat and never explicitly approved.
4. Owner: where do the first menus come from, and with what permission? Flyers from private groups can hold phone numbers.
5. Does the real API accept the request, and does the plan give access to the three models? One run over `examples/` with
   Haiku costs about US$0.01 in the API, or five short calls of the plan.
