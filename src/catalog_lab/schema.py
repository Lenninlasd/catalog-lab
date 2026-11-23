"""The shapes of the experiment: what the model returns, and what a person labels by hand."""

from typing import Literal

from pydantic import BaseModel, ConfigDict


class _Strict(BaseModel):
    # `forbid` puts `additionalProperties: false` in the JSON schema, which structured outputs require.
    model_config = ConfigDict(extra="forbid", strict=True)


class Product(_Strict):
    """One product as the model returns it. Every field is required, so "unknown" is an explicit null."""

    name: str
    variant: str | None
    # Before `price`, so the model copies the text first and then converts it.
    price_text: str | None
    price: int | None
    description: str | None


class Extraction(_Strict):
    is_menu: bool
    products: list[Product]


class GoldenProduct(_Strict):
    name: str
    variant: str | None = None
    price: int | None = None
    description: str | None = None


class GoldenMenu(_Strict):
    """The correct answer for one file, written by hand before seeing any model answer."""

    file: str
    kind: Literal["pdf", "flyer", "photo", "text"]
    trap: Literal["not_a_menu", "injection"] | None = None
    is_menu: bool = True
    products: list[GoldenProduct]
