"""Builds the request, calls the model, and classifies the answer. The call is a function, so it can be replaced:
`make_client_call` uses the API, and `claude_code.py` uses a Claude plan."""

import base64
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import ValidationError

from catalog_lab.dataset import MEDIA_TYPES, Case
from catalog_lab.prompt import SYSTEM_PROMPT, USER_PROMPT
from catalog_lab.schema import Extraction

MODELS = {
    "haiku": "claude-haiku-5-5",
    "sonnet": "claude-sonnet-5-5",
    "opus": "claude-opus-5-5",
}
# US dollars per million tokens, input and output (first-party API prices, checked 2026-11-03).
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
}
# Haiku 5.5 costs more for prompts over 100K tokens.
HAIKU_LONG_PROMPT_TOKENS = 100_000
HAIKU_LONG_PRICES = (0.50, 2.50)
# Thinking counts too: a menu of 95 products took 12500 with Haiku.
MAX_TOKENS = 64_000

CallModel = Callable[..., Any]


class AttemptFailed(Exception):
    """The answer broke its contract, so there is nothing to score. It was billed all the same."""

    def __init__(self, reason: str, response: Any):
        super().__init__(reason)
        self.input_tokens: int = response.usage.input_tokens
        self.output_tokens: int = response.usage.output_tokens


@dataclass(frozen=True)
class Attempt:
    status: Literal["ok", "refusal", "truncated"]
    extraction: Extraction | None
    raw_text: str
    stop_reason: str | None
    served_model: str
    input_tokens: int
    output_tokens: int
    seconds: float


def make_client_call() -> CallModel:
    import anthropic  # Imported here so scoring and tests never need it.

    client = anthropic.Anthropic()

    def call(**request: Any) -> Any:
        # The SDK requires streaming for an answer this long.
        with client.messages.stream(**request) as stream:
            return stream.get_final_message()

    return call


def build_request(case: Case, model: str, effort: str) -> dict[str, Any]:
    # No `fallbacks`: on a refusal another model would answer, and the score would not be this model's.
    return {
        "model": model,
        "max_tokens": MAX_TOKENS,
        "system": SYSTEM_PROMPT,
        "messages": [{"role": "user", "content": [_file_block(case), {"type": "text", "text": USER_PROMPT}]}],
        "output_config": {
            "effort": effort,
            "format": {"type": "json_schema", "schema": Extraction.model_json_schema()},
        },
    }


def _file_block(case: Case) -> dict[str, Any]:
    # The file name is never sent: it could give away the answer.
    media_type = MEDIA_TYPES[case.path.suffix.lower()]
    if media_type == "text/plain":
        return {"type": "text", "text": f"<file>\n{case.path.read_text(encoding='utf-8')}\n</file>"}
    data = base64.standard_b64encode(case.path.read_bytes()).decode("ascii")
    kind = "document" if media_type == "application/pdf" else "image"
    return {"type": kind, "source": {"type": "base64", "media_type": media_type, "data": data}}


def extract(case: Case, model: str, effort: str, call_model: CallModel) -> Attempt:
    started = time.perf_counter()
    response = call_model(**build_request(case, model, effort))
    seconds = time.perf_counter() - started

    if not response.model.startswith(model):
        raise AttemptFailed(f"asked for {model}, but {response.model} answered", response)

    raw_text = "".join(block.text for block in response.content if block.type == "text")
    status: Literal["ok", "refusal", "truncated"]
    extraction: Extraction | None = None
    match response.stop_reason:
        case "end_turn":
            status = "ok"
            try:
                extraction = Extraction.model_validate_json(raw_text)
            except ValidationError as error:
                raise AttemptFailed(f"the answer does not match the schema: {error}", response) from error
        case "refusal":
            status = "refusal"
        case "max_tokens":
            status = "truncated"
        case other:
            raise AttemptFailed(f"unexpected stop reason {other}", response)

    return Attempt(
        status=status,
        extraction=extraction,
        raw_text=raw_text,
        stop_reason=response.stop_reason,
        served_model=response.model,
        input_tokens=response.usage.input_tokens,
        output_tokens=response.usage.output_tokens,
        seconds=round(seconds, 2),
    )


def cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    input_price, output_price = PRICES[model]
    if model == "claude-haiku-5-5" and input_tokens > HAIKU_LONG_PROMPT_TOKENS:
        input_price, output_price = HAIKU_LONG_PRICES
    return (input_tokens * input_price + output_tokens * output_price) / 1_000_000
