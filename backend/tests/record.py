"""Record real answers from a provider, so that tests can replay them.

The owner runs this by hand, with a free key, and the name of a provider:

    uv run python -m backend.tests.record groq

It asks for the key and keeps it in memory only. A recording that exists is never replaced:
delete its two files to record it again. What the files hold is in recordings/README.md.
"""

import getpass
import json
import re
import sys
import time
import warnings
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

import httpx2

from backend.gateway.errors import Refusal
from backend.gateway.gemini import most_input, to_gemini
from backend.gateway.ledger import Price, Rates
from backend.gateway.providers import PROVIDERS
from backend.gateway.request import read_request
from backend.tests.openai_requests import REQUESTS, asked, tool, user

MODEL = "gemini-helium"
FOLDER = Path(__file__).parent / "recordings"

KEPT_HEADERS = {"content-type", "retry-after"}  # and each one with "ratelimit" in its name
# Google's errors can name the project of the key, and each answer has an id. A continuation
# token holds the model's encrypted state, so that somebody can go on with the answer.
PRIVATE = {
    "project": rb"(?i)(?<=projects/)[\w-]+|(?<=project=)[\w-]+|(?<=project )\d+",
    "account": rb"[\w.-]+@[\w.-]+\.gserviceaccount\.com",
    # A time, for example. A word in its place would not be JSON any more.
    "number": rb'(?:(?<=":)|(?<=": ))\d{10,}(?=\s*[,}\]])',
    # The other providers name an answer, a request, an organization or a user like this.
    # Before the numbers, because they are a part of it.
    "id": rb"\b(?:chatcmpl|cmpl|gen|req|org|user|proj)[-_](?=[\w-]*[0-9])[\w-]{6,}",
    "long number": rb"(?<![\w.])\d{10,}(?![\w.])",
    "answer id": rb'(?<="responseId": ")[^"]+|(?<="responseId":")[^"]+',
    "long id": rb"(?i)(?<![0-9a-z])[0-9a-f]{8}-?(?:[0-9a-f]{4}-?){3}[0-9a-f]{12}\b",
    "continuation token": rb'(?<="continuationToken": ")[^"]+|(?<="continuationToken":")[^"]+',
}


# Seconds before we ask an overloaded model again. Free models are often busy for a moment.
WAITS = (15, 30, 60)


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


@dataclass(frozen=True)
class Source:
    """A provider, and how it is recorded."""

    provider: str
    model: str
    calls: list[Call]
    # So that we stay below the lowest limit that the provider publishes for a free key.
    pause: float
    keys: str  # where the owner deletes a key
    note: str

    @property
    def address(self) -> str:
        return PROVIDERS[self.provider].address

    def path(self, call: Call) -> str:
        model = "does-not-exist" if call.name == "unknown_model" else self.model
        if self.provider == "gemini" and call.name == "unknown_model":
            model = "gemini-does-not-exist"
        return PROVIDERS[self.provider].path(model, call.stream)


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
    question = read_request(json.dumps(REQUESTS[name]).encode())
    body = to_gemini(question, MODEL)
    return Call(name, json.loads(body), shows=shows, limit=most_input(question, body))


GEMINI = [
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


ONE_TOOL = {"tools": [tool("get_weather")]}
ASK_ONE_CITY = asked(user("Use the tool: how is the weather in Köln?"), **ONE_TOOL)
# Requests as an app sends them. What a provider refuses at our gateway is left out below.
FOR_ALL: dict[str, tuple[dict, dict]] = {
    "plain": (REQUESTS["sent_plain"], {}),
    "stream_other_languages": (
        asked(user("Write one sentence about fog in German and one in Japanese, with an emoji.")),
        {"stream": True},
    ),
    "one_tool": (ASK_ONE_CITY, {"shows": '"tool_calls"'}),
    "tool_result": (ASK_ONE_CITY, {"follows": "one_tool"}),
    "two_tools_stream": (
        asked(user("Use the tool for both at once: the weather in Köln and in Bonn?"), **ONE_TOOL),
        {"stream": True, "shows": '"get_weather"', "times": 2},
    ),
    "cut_off_stream": (
        asked(user("Tell a long story about a snail."), max_tokens=60),
        {"stream": True, "shows": '"length"'},
    ),
    "settings": (
        asked(
            {"role": "developer", "content": [{"type": "text", "text": "Be short."}]},
            user("Count from one to ten in words, one per line."),
            temperature=0.2,
            top_p=0.9,
            stop=["five"],
        ),
        {},
    ),
    "seed": (asked(user("Say hello."), seed=7), {}),
    "one_tool_at_a_time": (ASK_ONE_CITY | {"parallel_tool_calls": False}, {}),
    "unknown_model": (asked(user("Hello")), {"status": 404, "shows": '"error"'}),
    **{name: (REQUESTS[name], {}) for name in REQUESTS if name != "sent_plain"},
    "sent_many_tools": (REQUESTS["sent_many_tools"], {"shows": '"tool_calls"'}),
}


def effort(provider: str) -> dict[str, str | None]:
    """The lowest that the model for the recordings knows. OpenRouter's does not know the field."""
    if provider == "openrouter":
        return {"reasoning_effort": None}  # the same as leaving it out
    return {"reasoning_effort": "medium" if provider == "nvidia" else "low"}


def through_the_gateway(provider: str, model: str) -> list[Call]:
    """Each body is exactly what the gateway would send for this provider."""
    speaks, calls = PROVIDERS[provider], []
    for name, (request, more) in FOR_ALL.items():
        request = request | {"model": f"{provider}/any"} | effort(provider)
        request |= {"stream": more.get("stream", False)}
        question = read_request(json.dumps(request).encode())
        named = "does-not-exist" if name == "unknown_model" else model
        try:
            # With a price of zero, OpenRouter also has to find a seller within a price.
            body = speaks.request(question, named, Price((Rates(0, 0),)))
        except Refusal:
            continue  # the guide says so, and nothing would be sent
        limit = 0 if name == "unknown_model" else speaks.most_input(question, body)
        more = {"shows": '"stop"'} | more
        calls.append(Call(name, json.loads(body), limit=limit, **more))
    return calls


FREE_NOTE = "Use a key without a payment method. Otherwise these calls can cost money."
SOURCES = {
    "gemini": Source(
        "gemini",
        MODEL,
        GEMINI,
        # Google shows the limits of a free project only after login. The lowest number of free
        # calls a minute that it publishes for any model is 5.
        13.0,
        "https://aistudio.google.com/api-keys",
        "Google may use what you send with a free key, and people may read it: "
        "https://aistudio.google.com/docs/terms#unpaid-services\n"
        "Use a key from a project without billing. With billing, these calls cost money.",
    )
}
# It has to know reasoning_effort: https://build.nvidia.com/nim/nemotron-3-ultra-550b-a55b/apireference
# (checked 2026-12-30). NVIDIA switches older models off, then every call gets status 410.
NVIDIA_MODEL = "nvidia/nemotron-3-ultra-550b-a55b"
# Free, and the owner's choice, because two others were overloaded. We only accept sellers that list
# every field we send. This one does not list "stop" and "parallel_tool_calls", so OpenRouter should
# refuse those two calls: https://openrouter.ai/api/v1/models (checked 2026-12-30).
OPENROUTER_MODEL = "nvidia/nemotron-3.5-super-vl:free"
# Model, pause and page of keys. Groq publishes 10 free calls a minute, OpenRouter 20 (checked
# 2026-12-29). For the other two we found no official number.
for provider, model, pause, keys in (
    ("nvidia", NVIDIA_MODEL, 5.0, "https://build.nvidia.com/settings/api-keys"),
    ("groq", "openai/gpt-oss-20b", 8.0, "https://console.groq.com/keys"),
    ("openrouter", OPENROUTER_MODEL, 5.0, "https://openrouter.ai/settings/keys"),
    ("wandb", "openai/gpt-oss-20b", 5.0, "https://forge.coreweave.com/settings"),
):
    calls = through_the_gateway(provider, model)
    SOURCES[provider] = Source(provider, model, calls, pause, keys, FREE_NOTE)


def go_on(call: Call, answer: bytes, provider: str) -> Call:
    """What an app sends after a tool call: the provider's own message, and the result."""
    try:
        said = json.loads(answer)["choices"][0]["message"]
        results = [
            {"role": "tool", "tool_call_id": call["id"], "content": json.dumps(RESULT)}
            for call in said["tool_calls"]
        ]
    except (ValueError, LookupError, TypeError):
        raise Stop(NO_CALL) from None
    request: dict = ASK_ONE_CITY | {"model": f"{provider}/any"} | effort(provider)
    request["messages"] = [*request["messages"], said, *results]
    try:
        question = read_request(json.dumps(request).encode())
    except Refusal as refusal:  # the names of fields only
        raise Stop(f"Our gateway refuses the provider's own message: {refusal}") from None
    body = PROVIDERS[provider].request(question, call.body["model"], Price((Rates(0, 0),)))
    limit = PROVIDERS[provider].most_input(question, body)
    return replace(call, body=json.loads(body), limit=limit)


NO_CALL = "The model did not call the tool, so there is no conversation to continue."


def continued(body: dict, answer: bytes, keep_signature: bool) -> dict:
    """The same conversation, with the model's tool call and our invented result."""
    try:
        said = json.loads(answer)["candidates"][0]["content"]
        calls = [part["functionCall"] for part in said["parts"] if "functionCall" in part]
    except (ValueError, LookupError):
        calls = []
    if not calls:
        raise Stop(NO_CALL)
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
        data, count = re.subn(pattern, b"0" if what == "number" else b"removed", data)
        if count:
            removed[what] = count
    return data, removed


def contains_key(data: bytes, key: str) -> bool:
    """Also finds a piece of the key, because an error may show only a part of it."""
    return any(key[at : at + 12].encode() in data for at in range(len(key) - 11))


def send(client: httpx2.Client, source: Source, key: str, call: Call) -> Recording:
    sent = json.dumps(call.body, ensure_ascii=False).encode()
    headers = PROVIDERS[source.provider].login(key) | {
        "Content-Type": "application/json",
        "Accept-Encoding": "identity",  # so that the bytes are the answer itself
    }
    try:
        answer = client.post(source.address + source.path(call), content=sent, headers=headers)
    except httpx2.HTTPError as problem:
        # Only the type: the text of some errors contains the header with the key.
        raise Stop(f"The connection failed: {type(problem).__name__}.") from None
    everything = b"\n".join(name + b": " + value for name, value in answer.headers.raw)
    if contains_key(everything + b"\n" + answer.content, key):
        raise LeakFound
    if answer.is_redirect:
        raise Stop("The provider answered with a redirect. It was not followed.")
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


def files_of(name: str, provider: str = "gemini") -> tuple[Path, Path]:
    folder = FOLDER / provider
    return folder / f"{name}.json", folder / f"{name}.body"


def is_recorded(name: str, provider: str) -> bool:
    return any(file.exists() for file in files_of(name, provider))


def record(source: Source, key: str, calls: list[Call], done: list[Recording]) -> None:
    """Adds to `done`, so that the caller keeps the good answers when a later call fails."""
    timeout = httpx2.Timeout(120, connect=10)
    # No settings from the environment: a proxy named there would be another address.
    with httpx2.Client(timeout=timeout, follow_redirects=False, trust_env=False) as client:
        for number, call in enumerate(calls):
            if number:
                time.sleep(source.pause)
            if call.follows:
                earlier = [r.body for r in done if r.call.name == call.follows]
                recorded = files_of(call.follows, source.provider)[1]
                answer = earlier[0] if earlier else recorded.read_bytes()
                if source.provider == "gemini":
                    keep = call.status == 200
                    call = replace(call, body=continued(call.body, answer, keep_signature=keep))
                else:
                    call = go_on(call, answer, source.provider)
            found = send(client, source, key, call)
            for wait in WAITS:
                asked_for = found.headers.get("retry-after", "")
                if found.status != 429 or (asked_for.isdigit() and int(asked_for) > max(WAITS)):
                    break
                print(f"  {call.name}: busy, asking again in {wait} seconds")
                time.sleep(wait)
                found = send(client, source, key, call)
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
    """The provider refused this body, so the next one can still work. With a wrong key, or in a
    country without the free tier, Google answers 400 too, but then no call can work."""
    if b"API_KEY_INVALID" in found.body or b"FAILED_PRECONDITION" in found.body:
        return False
    if b"data policy" in found.body:  # the privacy settings of the OpenRouter account
        return False
    # OpenRouter answers 404 if no seller supports all fields.
    return found.status in (400, 404, 422)


def compared(found: Recording) -> str:
    counts = re.findall(rb'"(?:promptTokenCount|prompt_tokens)": *([0-9]+)', found.body)
    if not counts:
        return "The provider did not say how many input tokens it counted."
    tokens = int(counts[-1])
    verdict = "OK" if tokens <= found.call.limit else "<- OVER OUR LIMIT, the cap does not hold"
    return f"input tokens: the provider counted {tokens}, we reserve {found.call.limit}  {verdict}"


def explain(found: Recording) -> str:
    try:
        said = json.loads(found.body)
        if "error" in said:
            error = said["error"]
            words = f"{error.get('status') or error.get('code')}: {error['message']}"
            # OpenRouter: what the seller behind it said.
            words += f" {(error.get('metadata') or {}).get('raw', '')}".rstrip()
        else:
            words = said["detail"]  # NVIDIA
    except (ValueError, KeyError, TypeError, AttributeError):
        words = "(no readable message)"
    first = f"The provider refused {found.call.name} with status {found.status}."
    if found.status == 429:
        first = (
            "A limit of the free tier is reached, or the model is overloaded. Try again later; the "
            "rest is still to do."
        )
    return f"{first}\n  It says: {words}"


def save(source: Source, recordings: list[Recording], key: str) -> None:
    """Checks all files first, then writes them. One bad file means that none is written."""
    files: list[tuple[Path, bytes]] = []
    for found in recordings:
        about = {
            "recorded": datetime.now(UTC).date().isoformat(),
            "request": {"method": "POST", "path": source.path(found.call), "body": found.call.body},
            "status": found.status,
            "headers": found.headers,
            "headers_left_out": found.left_out,
            "removed": found.removed,
        }
        text = json.dumps(about, ensure_ascii=False, indent=2) + "\n"
        info, body = files_of(found.call.name, source.provider)
        if is_recorded(found.call.name, source.provider):
            print(f"  {found.call.name} exists already and was not replaced.")
            continue
        files += [(info, text.encode()), (body, found.body)]
    if any(contains_key(data, key) for _, data in files):
        raise LeakFound
    (FOLDER / source.provider).mkdir(parents=True, exist_ok=True)
    for file, data in files:
        with file.open("xb") as new:  # "x" refuses to replace a file
            new.write(data)
        print(f"  saved {file}")


def plan(source: Source, calls: list[Call]) -> Iterator[str]:
    yield f"This sends {len(calls)} calls to {source.address}, model {source.model}."
    yield f"They take about {round(len(calls) * source.pause / 60) or 1} minutes."
    for call in calls:
        yield f"\n{call.name}: POST {source.path(call)}"
        yield "  " + json.dumps(call.body, ensure_ascii=False)
        if call.follows:
            kept = "with" if call.status == 200 else "WITHOUT"
            yield f"  then the answer of {call.follows}, {kept} its signature, and this result:"
            yield "  " + json.dumps(RESULT, ensure_ascii=False)
    yield f"\nThe texts are invented. {source.note}"


def ask_for_key() -> str:
    try:
        with warnings.catch_warnings():
            # getpass only warns when it cannot hide what is typed. We stop instead.
            warnings.simplefilter("error", getpass.GetPassWarning)
            key = getpass.getpass("Key (it stays hidden): ").strip()
    except (getpass.GetPassWarning, EOFError):
        raise Stop("The key cannot be hidden here. Run this in a normal terminal.") from None
    if not re.fullmatch(r"[A-Za-z0-9._-]{20,200}", key):
        raise Stop("This does not look like a key. Nothing was sent.")
    return key


def main(names: list[str]) -> int:
    if len(names) != 1 or names[0] not in SOURCES:
        print("Name one provider: " + ", ".join(SOURCES))
        return 1
    source = SOURCES[names[0]]
    calls = [call for call in source.calls if not is_recorded(call.name, source.provider)]
    if not calls:
        folder = FOLDER / source.provider
        print(f"Everything is recorded in {folder}. Delete files there to record them again.")
        return 0
    print("\n".join(plan(source, calls)))
    done: list[Recording] = []
    try:
        if input('\nType "yes" to send: ').strip().lower() != "yes":
            raise Stop("Nothing was sent.")
        key = ask_for_key()
        problem = None
        try:
            record(source, key, calls, done)
        except Stop as stop:
            problem = stop
        if done:
            save(source, done, key)
        if problem:
            raise problem
    except LeakFound:
        print("STOPPED: an answer contained the key. Nothing of this run was written.")
        print(f"Delete this key at {source.keys} and make a new one.")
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
    raise SystemExit(main(sys.argv[1:]))
