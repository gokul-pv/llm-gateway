"""Makes a table of reserve-*.jsonl: uv run python -m experiments.cap.compare FILES

Each cell is the middle of the rounds and, in brackets, the lowest and highest round.
"""

import json
import statistics
import sys
from pathlib import Path


def percentile(values: list[float], share: float) -> float:
    return sorted(values)[min(len(values) - 1, int(len(values) * share))]


def cell(each: list[float]) -> str:
    return f"{statistics.median(each):.1f} ({min(each):.1f} to {max(each):.1f})"


rounds = [json.loads(line) for name in sys.argv[1:] for line in Path(name).read_text().splitlines()]
versions = sorted({r["version"] for r in rounds})
for step in ("reserve", "settle"):
    print(f"\n| {step}, ms | Version | Rounds | p50 | p95 | p99 |\n|---|---|---|---|---|---|")
    for load in sorted(rounds[0]["timings_ms"]):
        for version in versions:
            mine = [r["timings_ms"][load][step] for r in rounds if r["version"] == version]
            cells = (cell([percentile(t, share) for t in mine]) for share in (0.5, 0.95, 0.99))
            print(f"| {load} | {version} | {len(mine)} | {' | '.join(cells)} |")
print("\nMost calls per second on one key:")
for version in versions:
    each = [r["most_calls_per_second_on_one_key"] for r in rounds if r["version"] == version]
    print(f"- {version}: {statistics.median(each):.0f} ({min(each)} to {max(each)})")
