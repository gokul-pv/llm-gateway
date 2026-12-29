"""Is our limit for input tokens ever too low? Compare it with real tokenizers.

    uv run --with tokenizers --with jinja2 python -m experiments.tokens.measure FOLDER

FOLDER has one folder for each model, with tokenizer.json, tokenizer_config.json and
chat_template.jinja from its page at Hugging Face. They are not in this repository, because they
have 60 MB. A chat template is the program that turns messages and tools into the one text that
the model reads. It adds words of its own, and those are what we could forget.

For each model, 1,000 requests go through the gateway's own code. The number that counts is the
smallest distance between our limit and the real count.
"""

import json
import random
import sys
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import jinja2
import tokenizers

from backend.gateway.providers import PROVIDERS
from backend.gateway.request import read_request

REQUESTS = 1000
# Letters that need many tokens: rare scripts, emoji with parts, half-used code points.
ALPHABETS = [
    "abcdefghijklmnopqrstuvwxyz ",
    "0123456789.,-+/*=()[]{}<>|\\\"'`~^",
    "\n\t \r",
    "äöüßéèñçøåþð",
    "日本語中文字漢語한국어",
    "กขฃคฅฆงจฉชซฌญ",
    "𒀀𒀁𒀂𓀀𓀁𓀂𝕬𝖆𐍈",
    "👩‍👩‍👧‍👦🏳️‍🌈🇩🇪🧑🏿‍🚀",
    "\u0301\u0302\u200b\u200d\ufe0f\u2028\ue000",
]
WORDS = ["hello", "<|im_start|>", "<|end|>", "function", "        ", "</tools>", "null", "1e999"]


def text(pick: random.Random, longest: int) -> str:
    letters = pick.choice(ALPHABETS) if pick.random() < 0.8 else "".join(ALPHABETS)
    found = "".join(pick.choices(letters, k=pick.randint(0, longest)))
    return found + pick.choice(WORDS) if pick.random() < 0.2 else found


def schema(pick: random.Random, depth: int = 2) -> dict:
    kind = pick.choice(["string", "number", "boolean", "array", "object"] if depth else ["string"])
    found: dict = {"type": kind}
    if pick.random() < 0.5:
        found["description"] = text(pick, 30)
    if kind == "string" and pick.random() < 0.3:
        found["enum"] = [text(pick, 5) for _ in range(pick.randint(1, 5))]
    if kind == "array":
        found["items"] = schema(pick, depth - 1)
    if kind == "object":
        found["properties"] = {f"p{i}": schema(pick, depth - 1) for i in range(pick.randint(0, 4))}
    return found


def tool(pick: random.Random, number: int) -> dict:
    function: dict = {"name": f"f{number}"}
    if pick.random() < 0.7:
        function["description"] = text(pick, 60)
    if pick.random() < 0.8:
        parts = {f"p{i}": schema(pick) for i in range(pick.randint(0, 4))}
        function["parameters"] = {"type": "object", "properties": parts}
        if parts and pick.random() < 0.3:
            # A long part, used often: some templates could write it out each time.
            function["parameters"]["$defs"] = {"a": {"type": "string", "description": "x" * 300}}
            parts |= {f"r{i}": {"$ref": "#/$defs/a"} for i in range(pick.randint(1, 9))}
    return {"type": "function", "function": function}


def request(pick: random.Random) -> dict:
    size = pick.choice([0, 1, 3, 50, 1000])
    messages: list[dict] = []
    if pick.random() < 0.4:
        messages.append({"role": "system", "content": text(pick, size)})
    tools = [tool(pick, i) for i in range(pick.choice([0, 0, 1, 2, 10]))]
    for turn in range(pick.choice([1, 1, 2, 30])):
        messages.append({"role": "user", "content": text(pick, size)})
        if tools and pick.random() < 0.5:
            arguments = json.dumps({"p0": text(pick, size)})
            call = {"id": f"c{turn}", "type": "function"}
            call["function"] = {"name": "f0", "arguments": arguments}  # type: ignore[assignment]
            messages.append({"role": "assistant", "content": None, "tool_calls": [call]})
            messages.append(
                {"role": "tool", "tool_call_id": f"c{turn}", "content": text(pick, size)}
            )
        elif pick.random() < 0.7:
            messages.append({"role": "assistant", "content": text(pick, size)})
    messages.append({"role": "user", "content": text(pick, size)})
    return {"model": "wandb/m", "messages": messages} | ({"tools": tools} if tools else {})


def counter(folder: Path) -> Callable[[dict], int]:
    """How many tokens the model reads, as the servers of open models count them."""
    tokenizer = tokenizers.Tokenizer.from_file(str(folder / "tokenizer.json")).compile()
    settings = json.loads((folder / "tokenizer_config.json").read_text())
    file = folder / "chat_template.jinja"
    template = settings.get("chat_template") or file.read_text()

    def refuse(message: str) -> None:
        raise ValueError(message)

    world = jinja2.Environment(  # noqa: S701  the result is a prompt and not a web page
        trim_blocks=True, lstrip_blocks=True, extensions=["jinja2.ext.loopcontrols"]
    )
    world.filters["tojson"] = lambda value, ensure_ascii=False, indent=None, **_: json.dumps(
        value, ensure_ascii=ensure_ascii, indent=indent
    )
    world.globals["raise_exception"] = refuse
    world.globals["strftime_now"] = lambda form: datetime.now(UTC).strftime(form)
    prompt = world.from_string(template)

    def count(body: dict) -> int:
        # Servers fill in what an app may leave out, before they use the template.
        messages = json.loads(json.dumps(body["messages"]))
        tools = [t["function"] for t in json.loads(json.dumps(body.get("tools", [])))]
        for function in tools:
            function.setdefault("description", "")
        for message in messages:
            message["content"] = message["content"] or ""
            for call in message.get("tool_calls", []):  # and they read these
                call["function"]["arguments"] = json.loads(call["function"]["arguments"])
        given = [{"type": "function", "function": function} for function in tools] or None
        written = prompt.render(messages=messages, tools=given, add_generation_prompt=True)
        return len(tokenizer.encode(written, add_special_tokens=False).ids)

    return count


def main() -> None:
    speaks = PROVIDERS["wandb"]
    for folder in sorted(path for path in Path(sys.argv[1]).iterdir() if path.is_dir()):
        count = counter(folder)
        pick = random.Random(1)
        distances, refused = [], Counter[str]()
        for _ in range(REQUESTS):
            wanted = request(pick)
            asked = read_request(json.dumps(wanted).encode())
            body = speaks.request(asked, "m", None)
            try:
                real = count(json.loads(body))
            except Exception as problem:
                refused[str(problem)[:80]] += 1  # the provider would refuse it too
                continue
            limit = speaks.most_input(asked, body)
            distances.append((limit - real, real, limit, bool(wanted.get("tools"))))
        print(f"\n{folder.name}: {len(distances)} requests, {sum(refused.values())} not possible")
        for problem_text, times in refused.items():
            print(f"  {times} times: {problem_text}")
        for with_tools in (False, True):
            least = min(d for d in distances if d[3] == with_tools)
            name = "with tools" if with_tools else "without tools"
            print(f"  {name}: smallest distance {least[0]} (real {least[1]}, limit {least[2]})")
        print(f"  limit too low: {sum(d[0] < 0 for d in distances)} times")


if __name__ == "__main__":
    main()
