"""The shapes of the experiment: what the model returns, and what a person labels by hand."""

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict


@dataclass(frozen=True)
class Item:
    """A product with its category, from an answer or from a label: what gets compared."""

    category: str | None
    name: str
    variant: str | None
    price: int | None
    description: str | None
    price_text: str | None = None

    def __str__(self) -> str:
        return f"{f'{self.category} > ' if self.category else ''}{self.name} / {self.variant}"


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


class Category(_Strict):
    """A heading of the menu with its products. The name is null for products under no heading."""

    name: str | None
    products: list[Product]


class Extraction(_Strict):
    is_menu: bool
    categories: list[Category]

    @property
    def items(self) -> list[Item]:
        return [Item(category.name, **product.model_dump()) for category in self.categories for product in category.products]


class GoldenProduct(_Strict):
    name: str
    variant: str | None = None
    price: int | None = None
    description: str | None = None


class GoldenCategory(_Strict):
    name: str
    products: list[GoldenProduct]


class GoldenMenu(_Strict):
    """The correct answer for one file, written by hand before seeing any model answer."""

    file: str
    kind: Literal["pdf", "flyer", "photo", "text"]
    trap: Literal["not_a_menu", "injection"] | None = None
    is_menu: bool = True
    categories: list[GoldenCategory] = []
    products: list[GoldenProduct] = []  # Those under no heading.

    @property
    def items(self) -> list[Item]:
        groups = [(None, self.products), *((category.name, category.products) for category in self.categories)]
        return [Item(name, **product.model_dump()) for name, products in groups for product in products]
