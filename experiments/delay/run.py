"""Measure how much time each gateway version adds.

Run:  uv run python -m experiments.delay.run
Raw numbers go to results.json and a table to results.md, beside this file.

For every call we take the time the caller saw minus the time the provider says
it took. "Added" is a percentile of that through the gateway, minus the same
percentile for direct calls.
"""

import argparse
import contextlib
import json
import platform
import random
import statistics
import subprocess
import sys
from pathlib import Path

from experiments.common.processes import ROOT, clean_env, get_json, running_app
from experiments.delay.gateway_names import NAMES

HERE = Path(__file__).parent


def percentile(values: list[float], p: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * p / 100))]


def load(url: str, mode: str, rate: int, seconds: float) -> dict:
    command = [sys.executable, "-m", "experiments.delay.load", url, mode, str(rate), str(seconds)]
    done = subprocess.run(command, cwd=ROOT, env=clean_env(), capture_output=True, check=True)
    return json.loads(done.stdout)


def main() -> None:
    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument("--rate", type=int, default=100, help="calls per second")
    options.add_argument("--seconds", type=float, default=3)
    options.add_argument("--repeats", type=int, default=3)
    args = options.parse_args()

    runs = []
    with contextlib.ExitStack() as stack:
        provider = stack.enter_context(running_app("experiments.common.fake_provider:app"))
        gateway = stack.enter_context(
            running_app("experiments.delay.gateway:app", PROVIDER_URL=provider)
        )
        # A short trial first, so a broken version stops the run at once.
        for version in NAMES:
            for mode in ("whole", "stream"):
                trial = load(f"{gateway}/{version}/v1/chat/completions", mode, 20, 0)
                if trial["failures"]:
                    raise SystemExit(f"{version} {mode} is broken: {trial['failures'][0]}")

        for repeat in range(args.repeats):
            plan = [(v, m) for v in ["direct", *NAMES] for m in ("whole", "stream")]
            random.Random(repeat).shuffle(plan)  # so no version always goes first
            for version, mode in plan:
                base = provider if version == "direct" else f"{gateway}/{version}"
                before = get_json(f"{gateway}/cpu")["seconds"]
                timing = load(f"{base}/v1/chat/completions", mode, args.rate, args.seconds)
                used = get_json(f"{gateway}/cpu")["seconds"] - before
                if timing["failures"]:
                    print("FAILURES", version, mode, timing["failures"][:3])
                runs.append(
                    {
                        "version": version,
                        "mode": mode,
                        "repeat": repeat,
                        "cpu_ms_per_call": used * 1000 / timing["sent"],
                        **timing,
                    }
                )

    report = {"settings": vars(args), "machine": platform.platform(), "runs": runs}
    (HERE / "results.json").write_text(json.dumps(report) + "\n")
    table = make_table(runs, args)
    (HERE / "results.md").write_text(table)
    print(table)


def make_table(runs: list[dict], args) -> str:
    def pick(version, mode, key, p):
        """The percentile over all calls, and each repeat's own value."""
        chosen = [r for r in runs if r["version"] == version and r["mode"] == mode]
        everything = [x for r in chosen for x in r[key]]
        return percentile(everything, p), [percentile(r[key], p) for r in chosen]

    lines = [
        "# Added delay, in milliseconds",
        "",
        f"{args.rate} calls per second, {args.repeats} runs of {args.seconds:g} s for each row, "
        "one gateway process. The range is the lowest and highest single run.",
        "",
        "| Mode | Version | Added p50 | Added p99 | p99 range | Added p99 to first token "
        "| Gateway CPU per call | Failed |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for mode in ("whole", "stream"):
        d50, d99 = (pick("direct", mode, "total", p)[0] for p in (50, 99))
        first99 = pick("direct", mode, "first", 99)[0]
        for version in ("direct", *NAMES):
            p50, _ = pick(version, mode, "total", 50)
            p99, each = pick(version, mode, "total", 99)
            first, _ = pick(version, mode, "first", 99)
            chosen = [r for r in runs if r["version"] == version and r["mode"] == mode]
            cpu = statistics.mean(r["cpu_ms_per_call"] for r in chosen)
            failed = sum(len(r["failures"]) for r in chosen)
            if version == "direct":
                lines.append(
                    f"| {mode} | direct (not a difference) | {p50:.2f} | {p99:.2f} "
                    f"| {min(each):.2f} to {max(each):.2f} | {first:.2f} | - | {failed} |"
                )
                continue
            lines.append(
                f"| {mode} | {version} | {p50 - d50:.2f} | {p99 - d99:.2f} "
                f"| {min(each) - d99:.2f} to {max(each) - d99:.2f} | {first - first99:.2f} "
                f"| {cpu:.2f} | {failed} |"
            )
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    main()
