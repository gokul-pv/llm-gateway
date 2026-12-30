"""Add OpenRouter's current prices to prices.csv: python -m backend.migrations.openrouter_prices

OpenRouter has hundreds of models and publishes their prices for programs, without a key. Only a
model whose price has changed gets new lines, from today on. A model that is gone, or that
costs more than its tokens now, gets a line that ends its price. Read them before you commit them.
"""

import csv
import sys
from collections.abc import Iterator
from datetime import UTC, date, datetime
from decimal import ROUND_UP, Decimal
from pathlib import Path

import httpx2

from backend.gateway.providers import PROVIDERS
from backend.migrations.prices import FILE, PriceLine, read_prices

SOURCE = "https://openrouter.ai/api/v1/models"
SMALLEST = Decimal("0.000000001")  # dollars for a million tokens: one nano-dollar


def rates(price: dict) -> dict:
    """From dollars for one token to dollars for a million."""

    def each(name: str) -> Decimal | None:
        value = Decimal(price.get(name) or 0)
        return (value * 10**6).quantize(SMALLEST, ROUND_UP) if value else None

    input, output = each("prompt") or Decimal(0), each("completion") or Decimal(0)
    written = each("input_cache_write")
    if written and written < input:  # it is a fee on top of the input, not a price instead of it
        written += input
    return {"input": input, "output": output, "cached": each("input_cache_read")} | {
        "written": written
    }


def lines_for(model: dict, today: date) -> Iterator[PriceLine]:
    """Nothing if tokens alone do not decide the price, because a cap could not hold then."""
    price = model["pricing"]
    steps = price.get("overrides", [])
    prices = [Decimal(price["prompt"]), Decimal(price["completion"])]
    if (
        model["architecture"]["output_modalities"] != ["text"]
        or model["id"].startswith("~")  # another name for whatever model is the newest
        or not PROVIDERS["openrouter"].only_tokens(model["id"])
        or min(prices) < 0  # it depends on the model that OpenRouter picks
        or Decimal(price.get("request", 0)) > 0
        or Decimal(price.get("internal_reasoning", 0)) > prices[1]
        or any("min_prompt_tokens" not in step for step in steps)  # it depends on the hour
    ):
        return
    for above, step in [(0, price)] + [(s["min_prompt_tokens"] - 1, price | s) for s in steps]:
        yield PriceLine(
            provider="openrouter",
            model=model["id"],
            starts_on=today,
            above_tokens=above,
            source=SOURCE,
            checked_on=today,
            **rates(step),
        )


def changed(known: list[PriceLine], models: list[dict], today: date) -> list[PriceLine]:
    latest: dict[str, list[PriceLine]] = {}
    for line in known:
        if line.provider == "openrouter":
            old = latest.get(line.model, [])
            same_day = old and old[0].starts_on == line.starts_on
            latest[line.model] = [*old, line] if same_day else [line]

    def numbers(lines: list[PriceLine]) -> list[tuple]:
        return [
            (x.above_tokens, x.input, x.output, x.cached, x.written)
            for x in lines
            if x.input is not None
        ]

    offered = {model["id"]: model for model in models}
    found = []
    for name in sorted(offered.keys() | latest.keys()):
        old = latest.get(name, [])
        if old and old[0].starts_on == today:
            continue  # a price counts from a day, so there cannot be two for the same day
        now = list(lines_for(offered[name], today)) if name in offered else []
        if numbers(now) != numbers(old):
            found += now or [old[0].model_copy(update=ended(today))]
    return found


def ended(today: date) -> dict:
    nothing = dict.fromkeys(("input", "output", "cached", "written"))
    return nothing | {"starts_on": today, "above_tokens": 0, "checked_on": today}


def write(lines: list[PriceLine], file: Path = FILE) -> None:
    with file.open("a", newline="") as text:
        writer = csv.writer(text, lineterminator="\n")
        for line in lines:
            values = line.model_dump().values()
            writer.writerow(
                format(v.normalize(), "f") if isinstance(v, Decimal) else v for v in values
            )


def main() -> None:
    answer = httpx2.get(SOURCE, timeout=30).raise_for_status()
    new = changed(list(read_prices()), answer.json()["data"], datetime.now(UTC).date())
    write(new)
    sys.stdout.write(f"{len(new)} new lines in {FILE.name}\n")


if __name__ == "__main__":
    main()
