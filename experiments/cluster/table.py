"""Short tables of the raw results.

uv run python -m experiments.cluster.table delay      # or steps, or streams
LAB_ON_AWS=yes uv run python -m ...                     # those of AWS. Its database shows as 0
"""

import json
import statistics
import sys
from collections import defaultdict

from experiments.cluster.lab import RESULTS


def cell(each: list[float]) -> str:
    return f"{statistics.median(each):.1f} ({min(each):.1f} to {max(each):.1f})"


rows = [json.loads(x) for x in (RESULTS / f"{sys.argv[1]}.jsonl").read_text().splitlines()]
groups = defaultdict(list)
for row in rows:
    groups[(row["test"], row["copies"], row.get("stream", True), row["calls_per_second"])].append(
        row
    )
print("| Test | Copies at the start | Stream | Calls/s | Rounds | Added p50 | Added p99 |", end="")
print(" Answered | Most open | Gateway | Database | Machine |\n" + "|---" * 12 + "|")
for (test, copies, stream, rate), found in groups.items():
    added = [f.get("added_ms") or f["first_piece_ms"] for f in found]
    good = sum(n for f in found for how, n in f["how"].items() if how.endswith(": answered"))
    every = sum(n for f in found for n in f["how"].values())
    used = [
        cell([f["processors_used"].get(part, 0) for f in found])
        for part in ("gateway", "database", "whole machine")
    ]
    print(
        f"| {test} | {copies} | {stream} | {rate:g} | {len(found)} "
        f"| {cell([a.get('p50', -1) for a in added])} | {cell([a.get('p99', -1) for a in added])} "
        f"| {good} of {every} | {max(f['most_open'] for f in found)} | {' | '.join(used)} |"
    )
