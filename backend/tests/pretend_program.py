"""Stands in for aws, kubectl and others while a test runs one of the scripts in deploy/aws/.

It notes how it was called, and answers with the first line of answers.json whose pattern fits. It
runs without the project's packages.
"""

import json
import re
import sys
from pathlib import Path

folder = Path(__file__).parent
name, args = Path(sys.argv[0]).name, " ".join(sys.argv[1:])
wants_input = "/dev/stdin" in args or args.endswith("--filename -")
call = {"call": f"{name} {args}", "input": sys.stdin.read() if wants_input else ""}
with (folder / "calls.jsonl").open("a") as log:
    log.write(json.dumps(call) + "\n")
for pattern, status, answer in json.loads((folder / "answers.json").read_text()):
    if re.search(pattern, call["call"]):
        print(answer)
        sys.exit(status)
