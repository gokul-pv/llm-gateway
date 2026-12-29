"""Put the prices of prices.csv into the database.

The file is the history of prices, and nobody changes a line in it: a new price is a new line with
the date from which it counts. So a cost of the past can always be explained.
"""

import csv
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Self

import asyncpg
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

FILE = Path(__file__).with_name("prices.csv")

ADD = """
INSERT INTO prices (provider, model, starts_on, above_tokens, input_nanos_per_million,
    output_nanos_per_million, cached_nanos_per_million, written_nanos_per_million, source)
VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
ON CONFLICT (provider, model, starts_on, above_tokens) DO UPDATE SET source = excluded.source
WHERE (prices.input_nanos_per_million, prices.output_nanos_per_million,
        prices.cached_nanos_per_million, prices.written_nanos_per_million)
    IS NOT DISTINCT FROM (excluded.input_nanos_per_million, excluded.output_nanos_per_million,
        excluded.cached_nanos_per_million, excluded.written_nanos_per_million)
RETURNING true
"""

Dollars = Annotated[Decimal, Field(ge=0, le=10_000, decimal_places=9)]
OrEmpty = BeforeValidator(lambda text: text or None)


class PriceLine(BaseModel):
    """Dollars for a million tokens, as the providers write them."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    provider: str
    model: str
    starts_on: date
    above_tokens: Annotated[int, Field(ge=0)]  # counts for a request with more input than this
    # Both empty: the price ends on this day. We have none from then on.
    input: Annotated[Dollars | None, OrEmpty]
    output: Annotated[Dollars | None, OrEmpty]
    # Empty: the provider names no such price, so it is the price of any other input.
    cached: Annotated[Dollars | None, OrEmpty]  # input read from the provider's cache
    written: Annotated[Dollars | None, OrEmpty]  # input that the provider also keeps in its cache
    source: str
    checked_on: date

    @model_validator(mode="after")
    def both_or_neither(self) -> Self:
        if (self.input is None) != (self.output is None):
            raise ValueError("a price needs both input and output")
        return self


def nanos(dollars: Decimal | None) -> int | None:
    return None if dollars is None else int(dollars * 10**9)


def read_prices(file: Path = FILE) -> Iterator[PriceLine]:
    with file.open(newline="") as text:
        for row in csv.DictReader(text):
            yield PriceLine.model_validate(row)


async def load_prices(url: str, file: Path = FILE) -> int:
    """All lines or none. Repeating it changes nothing."""
    lines = list(read_prices(file))
    connection = await asyncpg.connect(url)
    try:
        async with connection.transaction():
            for p in lines:
                rates = [nanos(rate) for rate in (p.input, p.output, p.cached, p.written)]
                key = (p.provider, p.model, p.starts_on, p.above_tokens)
                if not await connection.fetchval(ADD, *key, *rates, p.source):
                    raise ValueError(
                        f"{p.provider}/{p.model} already has another price from {p.starts_on}. "
                        "Add a new line with a later date instead of changing one."
                    )
    finally:
        await connection.close()
    return len(lines)
