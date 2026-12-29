"""Record real answers from Gemini, so that tests can replay them.

The owner runs this by hand, with a free key:

    uv run python -m backend.tests.record_gemini

It asks for the key and keeps it in memory only. A recording that exists is never replaced:
delete its two files to record it again. What the files hold is in recordings/README.md.
"""

import getpass
import json
import re
import time
import warnings
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

import httpx2

from backend.gateway.gemini import most_input, to_gemini
from backend.gateway.request import read_request
from backend.tests.openai_requests import REQUESTS

ADDRESS = "https://generativelanguage.googleapis.com"
MODEL = "gemini-helium"
FOLDER = Path(__file__).parent / "recordings" / "gemini"
# Google shows the limits of a free project only after login. The lowest number of free calls a
# minute that it publishes for any model is 5, so we stay below that.
PAUSE_SECONDS = 13.0
TERMS = "https://aistudio.google.com/docs/terms#unpaid-services"

KEPT_HEADERS = {"content-type", "retry-after"}  # and each one with "ratelimit" in its name
# Google's errors can name the project of the key, and each answer has an id. A continuation
# token holds the model's encrypted state, so that somebody can go on with the answer.
PRIVATE = {
    "project": rb"(?i)(?<=projects/)[\w-]+|(?<=project=)[\w-]+|(?<=project )\d+",
    "account": rb"[\w.-]+@[\w.-]+\.gserviceaccount\.com",
    "long number": rb"(?<![\w.])\d{10,}(?![\w.])",
    "answer id": rb'(?<="responseId": ")[^"]+|(?<="responseId":")[^"]+',
    "continuation token": rb'(?<="continuationToken": ")[^"]+|(?<="continuationToken":")[^"]+',
}


class Stop(Exception):
    """Ends the run. The text is for the owner."""


class LeakFound(Exception):
    """The key came back in an answer."""


@dataclass(frozen=True)
class Call:
    name: str
    body: dict
    stream: bool = False
    status: int = 200
    # What the answer must contain, and how often at least. Otherwise the owner is told.
    shows: str = "STOP"
    times: int = 1
    follows: str = ""  # continues the conversation of this recording
    limit: int = 0  # the input tokens that the gateway would reserve, if it made the body

    @property
    def path(self) -> str:
        model = "gemini-does-not-exist" if self.name == "unknown_model" else MODEL
        way = "streamGenerateContent?alt=sse" if self.stream else "generateContent"
        return f"/v1/models/{model}:{way}"


@dataclass(frozen=True)
class Recording:
    call: Call
    status: int
    headers: dict[str, str]
    body: bytes
    left_out: list[str]  # names only
    removed: dict[str, int]


def ask(text: str, config: dict | None = None) -> dict:
    usual = {"maxOutputTokens": 2000, "thinkingConfig": {"thinkingLevel": "minimal"}}
    user = {"role": "user", "parts": [{"text": text}]}
    return {"contents": [user], "generationConfig": usual | (config or {})}


WEATHER = {
    "tools": [
        {
            "functionDeclarations": [
                {
                    "name": "get_weather",
                    "description": "Current weather in one city",
                    "parametersJsonSchema": {
                        "type": "object",
                        "properties": {"city": {"type": "string"}},
                        "required": ["city"],
                    },
                }
            ]
        }
    ]
}
ONE_CITY = ask("Use the tool: how is the weather in Köln?") | WEATHER
RESULT = {"temperature_celsius": 18, "sky": "light rain ☔"}
PERSON = {
    "type": "object",
    "properties": {"name": {"type": "string"}, "age": {"type": "integer"}},
    "required": ["name", "age"],
}


def translated(name: str, shows: str = "STOP") -> Call:
    """A call with exactly the bytes that the gateway would send."""
    asked = read_request(json.dumps(REQUESTS[name]).encode())
    body = to_gemini(asked, MODEL)
    return Call(name, json.loads(body), shows=shows, limit=most_input(asked, body))


CALLS = [
    Call(
        "plain",
        ask("What colour is a ripe banana?")
        | {"systemInstruction": {"parts": [{"text": "Answer in one short sentence."}]}},
    ),
    Call(
        "stream_other_languages",
        ask(
            "Write about a lighthouse in the fog: three sentences in German, then three in "
            "Japanese, then one line with five emoji."
        ),
        stream=True,
    ),
    Call("one_tool", ONE_CITY, shows='"functionCall"'),
    Call("tool_result", ONE_CITY, follows="one_tool"),
    # A gateway loses the signature if its own format has no place for it.
    Call(
        "tool_result_without_signature",
        ONE_CITY,
        stream=True,
        status=400,
        shows="signature",
        follows="one_tool",
    ),
    Call(
        "two_tools_stream",
        ask("Use the tool for both at once: how is the weather in Köln and in Bonn?") | WEATHER,
        stream=True,
        shows='"functionCall"',
        times=2,
    ),
    Call(
        "cut_off_stream",
        ask("Tell a long story about a snail who wants to see the sea.", {"maxOutputTokens": 60}),
        stream=True,
        shows="MAX_TOKENS",
    ),
    Call(
        "thinking_stream",
        ask(
            "Three friends share 17 apples. Ada gets twice as many as Ben, and Cem gets 2 more "
            "than Ben. Is that possible with whole apples?",
            {"thinkingConfig": {"thinkingLevel": "low", "includeThoughts": True}},
        ),
        stream=True,
        shows="thoughtsTokenCount",
    ),
    Call(
        "json",
        ask(
            "Invent a person for a fairy tale.",
            {"responseMimeType": "application/json", "responseJsonSchema": PERSON},
        ),
    ),
    Call(
        "stop_word",
        ask("Count from one to ten in words, one per line.", {"stopSequences": ["five"]}),
    ),
    Call("unknown_model", ask("Hello"), status=404, shows='"error"'),
    translated("sent_plain"),
    translated("sent_tool_without_signature"),
    translated("sent_repeated_schema"),
    translated("sent_large_schema"),
    translated("sent_many_tools", shows='"functionCall"'),
    translated("sent_json_object"),
]


def continued(body: dict, answer: bytes, keep_signature: bool) -> dict:
    """The same conversation, with the model's tool call and our invented result."""
    try:
        said = json.loads(answer)["candidates"][0]["content"]
        calls = [part["functionCall"] for part in said["parts"] if "functionCall" in part]
    except (ValueError, LookupError):
        calls = []
    if not calls:
        raise Stop("The model did not call the tool, so there is no conversation to continue.")
    if not keep_signature:
        parts = [{k: v for k, v in p.items() if k != "thoughtSignature"} for p in said["parts"]]
        said = said | {"parts": parts}
    results = [
        # The id is optional in Google's reference.
        {"functionResponse": {k: c[k] for k in ("id", "name") if k in c} | {"response": RESULT}}
        for c in calls
    ]
    return body | {"contents": [*body["contents"], said, {"role": "user", "parts": results}]}


def without_private(data: bytes) -> tuple[bytes, dict[str, int]]:
    removed = {}
    for what, pattern in PRIVATE.items():
        data, count = re.subn(pattern, b"removed", data)
        if count:
            removed[what] = count
    return data, removed


def contains_key(data: bytes, key: str) -> bool:
    """Also finds a piece of the key, because an error may show only a part of it."""
    return any(key[at : at + 12].encode() in data for at in range(len(key) - 11))


def send(client: httpx2.Client, key: str, call: Call) -> Recording:
    sent = json.dumps(call.body, ensure_ascii=False).encode()
    headers = {
        "x-goog-api-key": key,
        "Content-Type": "application/json",
        "Accept-Encoding": "identity",  # so that the bytes are the answer itself
    }
    try:
        answer = client.post(ADDRESS + call.path, content=sent, headers=headers)
    except httpx2.HTTPError as problem:
        # Only the type: the text of some errors contains the header with the key.
        raise Stop(f"The connection failed: {type(problem).__name__}.") from None
    everything = b"\n".join(name + b": " + value for name, value in answer.headers.raw)
    if contains_key(everything + b"\n" + answer.content, key):
        raise LeakFound
    if answer.is_redirect:
        raise Stop("Google answered with a redirect. It was not followed.")
    body, removed = without_private(answer.content)
    kept, left_out = {}, []
    for name, value in answer.headers.items():
        if name in KEPT_HEADERS or "ratelimit" in name:
            clean, found = without_private(value.encode())
            kept[name] = clean.decode()
            removed |= {f"{what} in {name}": count for what, count in found.items()}
        else:
            left_out.append(name)
    return Recording(call, answer.status_code, kept, body, sorted(left_out), removed)


def files_of(name: str) -> tuple[Path, Path]:
    return FOLDER / f"{name}.json", FOLDER / f"{name}.body"


def is_recorded(name: str) -> bool:
    return any(file.exists() for file in files_of(name))


def record(key: str, calls: list[Call], done: list[Recording]) -> None:
    """Adds to `done`, so that the caller keeps the good answers when a later call fails."""
    timeout = httpx2.Timeout(120, connect=10)
    # No settings from the environment: a proxy named there would be another address.
    with httpx2.Client(timeout=timeout, follow_redirects=False, trust_env=False) as client:
        for number, call in enumerate(calls):
            if number:
                time.sleep(PAUSE_SECONDS)
            if call.follows:
                earlier = [r.body for r in done if r.call.name == call.follows]
                answer = earlier[0] if earlier else files_of(call.follows)[1].read_bytes()
                body = continued(call.body, answer, keep_signature=call.status == 200)
                call = replace(call, body=body)
            found = send(client, key, call)
            if found.status not in (200, call.status) and not about_the_request(found):
                # A real error is worth keeping too, but not under the name of this call.
                done.append(replace(found, call=replace(call, name=f"error_{found.status}")))
                raise Stop(explain(found))
            done.append(found)
            seen = found.body.count(call.shows.encode())
            note = "" if seen >= call.times else f"  <- expected {call.shows} x{call.times}"
            if found.status != call.status:
                note += f"  <- expected status {call.status}"
            print(f"  {call.name}: {found.status}, {len(found.body)} bytes{note}")
            if found.status not in (200, call.status):
                print(f"  {explain(found)}")
            elif call.limit:
                print(f"    {compared(found)}")


def about_the_request(found: Recording) -> bool:
    """Google refused this body, so the next one can still work. With a wrong key, or in a
    country without the free tier, it answers 400 too, but then no call can work."""
    refused = found.status == 400 and b'"INVALID_ARGUMENT"' in found.body
    return refused and b"API_KEY_INVALID" not in found.body


def compared(found: Recording) -> str:
    counts = re.findall(rb'"promptTokenCount": *([0-9]+)', found.body)
    if not counts:
        return "Google did not say how many input tokens it counted."
    tokens = int(counts[-1])
    verdict = "OK" if tokens <= found.call.limit else "<- OVER OUR LIMIT, the cap does not hold"
    return f"input tokens: Google counted {tokens}, we reserve {found.call.limit}  {verdict}"


def explain(found: Recording) -> str:
    try:
        error = json.loads(found.body)["error"]
        words = f"{error['status']}: {error['message']}"
    except (ValueError, KeyError, TypeError):
        words = "(no readable message)"
    first = f"Google refused {found.call.name} with status {found.status}."
    if found.status == 429:
        first = "A limit of the free tier is reached. Try again later; the rest is still to do."
    return f"{first}\n  Google says: {words}"


def save(recordings: list[Recording], key: str) -> None:
    """Checks all files first, then writes them. One bad file means that none is written."""
    files: list[tuple[Path, bytes]] = []
    for found in recordings:
        about = {
            "recorded": datetime.now(UTC).date().isoformat(),
            "request": {"method": "POST", "path": found.call.path, "body": found.call.body},
            "status": found.status,
            "headers": found.headers,
            "headers_left_out": found.left_out,
            "removed": found.removed,
        }
        text = json.dumps(about, ensure_ascii=False, indent=2) + "\n"
        info, body = files_of(found.call.name)
        if is_recorded(found.call.name):
            print(f"  {found.call.name} exists already and was not replaced.")
            continue
        files += [(info, text.encode()), (body, found.body)]
    if any(contains_key(data, key) for _, data in files):
        raise LeakFound
    FOLDER.mkdir(parents=True, exist_ok=True)
    for file, data in files:
        with file.open("xb") as new:  # "x" refuses to replace a file
            new.write(data)
        print(f"  saved {file}")


def plan(calls: list[Call]) -> Iterator[str]:
    yield f"This sends {len(calls)} calls to {ADDRESS}, model {MODEL}."
    yield f"They take about {round(len(calls) * PAUSE_SECONDS / 60) or 1} minutes."
    for call in calls:
        yield f"\n{call.name}: POST {call.path}"
        yield "  " + json.dumps(call.body, ensure_ascii=False)
        if call.follows:
            kept = "with" if call.status == 200 else "WITHOUT"
            yield f"  then the answer of {call.follows}, {kept} its signature, and this result:"
            yield "  " + json.dumps(RESULT, ensure_ascii=False)
    yield "\nThe texts are invented. Google may use what you send with a free key, and people"
    yield f"may read it: {TERMS}"
    yield "Use a key from a project without billing. With billing, these calls cost money."


def ask_for_key() -> str:
    try:
        with warnings.catch_warnings():
            # getpass only warns when it cannot hide what is typed. We stop instead.
            warnings.simplefilter("error", getpass.GetPassWarning)
            key = getpass.getpass("Gemini key (it stays hidden): ").strip()
    except (getpass.GetPassWarning, EOFError):
        raise Stop("The key cannot be hidden here. Run this in a normal terminal.") from None
    if not re.fullmatch(r"[A-Za-z0-9._-]{20,200}", key):
        raise Stop("This does not look like a key. Nothing was sent.")
    return key


def main() -> int:
    calls = [call for call in CALLS if not is_recorded(call.name)]
    if not calls:
        print(f"Everything is recorded in {FOLDER}. Delete files there to record them again.")
        return 0
    print("\n".join(plan(calls)))
    done: list[Recording] = []
    try:
        if input('\nType "yes" to send: ').strip().lower() != "yes":
            raise Stop("Nothing was sent.")
        key = ask_for_key()
        problem = None
        try:
            record(key, calls, done)
        except Stop as stop:
            problem = stop
        if done:
            save(done, key)
        if problem:
            raise problem
    except LeakFound:
        print("STOPPED: an answer contained the key. Nothing of this run was written.")
        print("Delete this key at https://aistudio.google.com/api-keys and make a new one.")
        return 1
    except Stop as stop:
        print(f"STOPPED: {stop}")
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nSTOPPED. Nothing of this run was written.")
        return 1
    print("Done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
