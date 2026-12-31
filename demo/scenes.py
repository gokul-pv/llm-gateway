"""The order of the video, and the captions of each scene with their seconds.

Pictures are in scenes.html. Every number comes from a result file. Without one, the text says so.
"""

import json
from pathlib import Path

from experiments.delay.run import percentile

ROOT = Path(__file__).resolve().parents[1]
FASTEST_READER = 15  # characters a second


def read(path: str) -> dict:
    file = ROOT / path
    return json.loads(file.read_text()) if file.exists() else {}


def numbers() -> dict:
    """Everything that the scenes may show. A missing file leaves an empty entry."""
    delay = read("experiments/delay/results.json").get("runs", [])

    def middle(version: str) -> float:
        chosen = [r for r in delay if (r["version"], r["mode"]) == (version, "stream")]
        return percentile([ms for run in chosen for ms in run["total"]], 50)

    return {
        "cap": read("demo/results/cap.json"),
        "backup": read("demo/results/backup.json"),
        "added_ms": round(middle("shared") - middle("direct"), 1) if delay else None,
    }


def cap_captions() -> list[tuple[str, float]]:
    cap = read("demo/results/cap.json")
    if not cap:
        return [("40 calls at once: not measured yet.", 4)]
    ended = f"{cap['answered']} get an answer. {cap['refused']} are refused before they cost money."
    held = "under" if cap["bill_nanos"] <= cap["cap_nanos"] else "OVER"
    return [
        (f"{cap['sent']} calls start together. The cap is ${cap['cap_nanos'] / 10**9:.2f}.", 4),
        (ended, 5),
        (
            f"The provider's own bill is {held} the cap. (Pretend provider)",
            5,
        ),
    ]


def backup_captions() -> list[tuple[str, float]]:
    backup = read("demo/results/backup.json")
    if not backup:
        return [("A provider fails: not measured yet.", 4)]
    counted = f"{backup['answered']} of {backup['sent']} calls got an answer."
    return [
        ("A provider answers. Then we switch it off.", 3.5),
        ("The backup that the user chose takes over.", 3.5),
        (f"{counted} (Real run, pretend providers)", 4),
    ]


SCENES: dict[str, list[tuple[str, float]]] = {
    "cap": cap_captions(),
    "six": [
        ("Six providers: six keys and six bills to watch.", 4),
        ("Your apps now use one address, with a cap for each paid key.", 5),
    ],
    "title": [("One address, and spending caps that hold.", 4)],
    "page": [
        ("Sign in with GitHub. (Here: a pretend GitHub)", 3.5),
        ("Add a provider key. It is stored encrypted.", 4),
        ("Set a spending cap for each month.", 5),
        ("Create an app. Its key is shown only once.", 5),
    ],
    "code": [
        ("In your OpenAI program, two lines point to the gateway.", 4.5),
        ("The model's name also says which provider to use.", 4),
    ],
    "way": [
        ("Check: who is calling, and with which model?", 3),
        ("Reserve the most that this call can cost.", 3),
        ("Forward it, only if that fits under the cap.", 3),
        ("Settle: replace the reservation with the real cost.", 3.5),
    ],
    "backup": backup_captions(),
    "trace": [("PLACEHOLDER: the pipeline, and a trace in Jaeger.", 4)],
    "rollback": [("PLACEHOLDER: a bad version goes back by itself.", 4)],
    "unsigned": [("PLACEHOLDER: the cluster refuses unsigned code.", 4)],
    "numbers": [
        ("Measured on two computers, with pretend providers.", 5),
        ("PLACEHOLDER: AWS is not measured yet.", 4),
    ],
    "removed": [("PLACEHOLDER: everything on AWS is removed again.", 4)],
    "link": [("The code, the tests and the decisions are public.", 5)],
}

for _name, _captions in SCENES.items():
    for _text, _seconds in _captions:
        if len(_text) > FASTEST_READER * _seconds:
            raise ValueError(f"{_name}: too fast to read: {_text}")
