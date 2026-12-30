"""The command that records real providers: what happens to the key, and to files that exist."""

import json
import subprocess
import sys
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx2
import pytest

from backend.gateway.gemini import NO_SIGNATURE, to_gemini
from backend.gateway.providers import PROVIDERS
from backend.gateway.request import read_request
from backend.tests import record
from backend.tests.openai_requests import REQUESTS
from backend.tests.pretend_recorded import CONTINUE, IDS, PROJECT, SIGNATURE
from experiments.common.processes import ROOT, clean_env, running_app

KEY = "fake-key-that-must-never-show-up"
Run = Callable[..., tuple[int, str, list[dict]]]


@pytest.fixture
def run(monkeypatch, tmp_path, capsys) -> Iterator[Run]:
    """Runs the command against the pretend Gemini. Gives its code, its output and what arrived."""
    with running_app("backend.tests.pretend_recorded:app") as url:

        def go(
            way: str = "good", says: str = "yes", provider: str = "gemini", waits: tuple = ()
        ) -> tuple[int, str, list[dict]]:
            real: Any = PROVIDERS[provider]
            monkeypatch.setitem(PROVIDERS, provider, replace(real, address=f"{url}/{way}/v1"))
            quick = replace(record.SOURCES[provider], pause=0)
            monkeypatch.setitem(record.SOURCES, provider, quick)
            monkeypatch.setattr(record, "FOLDER", tmp_path)
            monkeypatch.setattr(record, "WAITS", waits)
            monkeypatch.setattr("builtins.input", lambda _: says)
            monkeypatch.setattr("getpass.getpass", lambda _: KEY)
            code = record.main([provider])
            printed = capsys.readouterr()
            seen = httpx2.get(f"{url}/seen", trust_env=False).json()
            return code, printed.out + printed.err, seen

        yield go


def files(folder: Path) -> dict[str, bytes]:
    return {file.name: file.read_bytes() for file in folder.rglob("*") if file.is_file()}


def test_records_everything_and_the_key_only_in_a_header(run, tmp_path):
    code, printed, seen = run()

    assert code == 0, printed
    assert "<- expected" not in printed
    assert len(seen) == len(record.GEMINI)
    assert all(call["key"] == KEY and KEY not in call["address"] for call in seen)
    saved = files(tmp_path)
    assert set(saved) == {f"{c.name}.{end}" for c in record.GEMINI for end in ("json", "body")}
    assert KEY not in printed
    assert not any(KEY.encode() in data for data in saved.values())


def test_keeps_the_bytes_and_only_harmless_headers(run, tmp_path):
    run()
    saved = files(tmp_path)

    # Exactly as it was sent, with its line ends, except for what is removed.
    body = saved["cut_off_stream.body"]
    assert body.startswith(b'data: {"candidates"') and body.endswith(b'"removed"}\r\n\r\n')
    assert "Köln ☔".encode() in body
    about = json.loads(saved["cut_off_stream.json"])
    assert about["removed"] == {"answer id": 1, "continuation token": 1}
    assert about["headers"].keys() == {"content-type", "x-ratelimit-remaining"}
    assert "x-private" in about["headers_left_out"]
    assert not any(b"private-value" in data for data in saved.values())
    assert not any(PROJECT.encode() in data for data in saved.values())
    assert not any(CONTINUE.encode() in data for data in saved.values())
    assert json.loads(saved["unknown_model.json"])["removed"] == {"project": 1}


def test_the_tool_conversation_continues_the_real_answer(run):
    _, _, seen = run()
    long = [c["body"]["contents"] for c in seen if len(c["body"]["contents"]) == 3]
    with_it, without, _ = long  # the last one is translated by the gateway

    assert with_it[1]["parts"][0]["thoughtSignature"] == SIGNATURE
    assert "thoughtSignature" not in without[1]["parts"][0]
    for contents in (with_it, without):
        result = contents[2]["parts"][0]["functionResponse"]
        assert (result["id"], result["name"]) == ("id-Köln", "get_weather")


def test_the_gateways_own_requests_are_sent_byte_for_byte(run):
    """Otherwise the real Gemini would not judge what the gateway sends."""
    _, _, seen = run()
    ours = [call["body"] for call in seen[-len(REQUESTS) :]]
    for body, asked in zip(ours, REQUESTS.values(), strict=True):
        expected = to_gemini(read_request(json.dumps(asked).encode()), record.MODEL)
        assert json.dumps(body, ensure_ascii=False).encode() == expected
        assert body["cacheControl"] == {"mode": "OFF"}
    _, conversation, repeated, schema, tools, json_object = ours
    call, result = (content["parts"][0] for content in conversation["contents"][1:])
    assert call["thoughtSignature"] == NO_SIGNATURE
    assert result["functionResponse"]["response"] == {"result": "18 degrees, light rain ☔"}
    assert json.dumps(repeated).count("#/$defs/station") == 25
    assert 3000 < len(json.dumps(schema["generationConfig"]["responseJsonSchema"])) < 5000
    assert len(tools["tools"][0]["functionDeclarations"]) == 20
    assert json_object["generationConfig"]["responseMimeType"] == "application/json"


@pytest.mark.parametrize(("way", "verdict"), [("good", "OK"), ("costly", "OVER OUR LIMIT")])
def test_the_owner_sees_at_once_whether_a_limit_is_broken(run, way, verdict):
    _, printed, _ = run(way)
    lines = [line for line in printed.splitlines() if "we reserve" in line]
    assert len(lines) == len(REQUESTS)
    assert all(verdict in line for line in lines)


def test_a_refused_request_does_not_stop_the_others(run, tmp_path):
    code, printed, seen = run("no-large-schema")

    assert code == 0
    assert "The schema is too large." in printed
    assert len(seen) == len(record.GEMINI)
    saved = files(tmp_path)
    assert json.loads(saved["sent_large_schema.json"])["status"] == 400
    assert json.loads(saved["sent_json_object.json"])["status"] == 200


@pytest.mark.parametrize("way", ["bad-key", "wrong-country"])
def test_a_refusal_that_is_not_about_the_request_stops(run, tmp_path, way):
    """Saved under the names of the calls, it would look as if they were recorded."""
    code, _, seen = run(way)

    assert code == 1
    assert len(seen) == 1
    assert set(files(tmp_path)) == {"error_400.json", "error_400.body"}


@pytest.mark.parametrize("way", ["leak-in-body", "leak-of-a-part", "leak-in-header"])
def test_a_leak_stops_the_writing_of_the_whole_run(run, tmp_path, way):
    code, printed, seen = run(way)

    assert code == 1
    assert len(seen) == 3  # the two answers before it were good
    assert "contained the key" in printed
    assert KEY[:12] not in printed
    assert files(tmp_path) == {}


def test_a_redirect_is_not_followed(run, tmp_path):
    code, printed, seen = run("redirect")

    assert code == 1
    assert "redirect" in printed
    assert len(seen) == 1 and "elsewhere" not in seen[0]["address"]
    assert files(tmp_path) == {}


def test_a_limit_ends_the_run_and_the_next_one_replaces_nothing(run, tmp_path):
    code, printed, _ = run("limit")

    assert code == 1
    assert "limit of the free tier" in printed
    assert PROJECT not in printed
    first = files(tmp_path)
    assert len(first) == 6  # two good answers and the refusal
    assert json.loads(first["error_429.json"])["headers"]["retry-after"] == "30"
    assert not any(PROJECT.encode() in data for data in first.values())

    # The limit still holds, and its answer differs only in the date it was recorded.
    (tmp_path / "gemini" / "error_429.body").write_bytes(b"older")
    first["error_429.body"] = b"older"
    code, printed, _ = run("limit")
    assert code == 1
    assert "was not replaced" in printed
    assert files(tmp_path) == first

    code, _, seen = run()
    assert code == 0
    assert len(seen) == 4 + len(record.GEMINI) - 2
    assert first.items() <= files(tmp_path).items()


def test_nothing_is_sent_without_a_yes(run, tmp_path):
    code, printed, seen = run(says="")

    assert code == 1
    assert "Nothing was sent" in printed
    assert seen == []
    assert files(tmp_path) == {}


def test_a_proxy_from_the_environment_is_not_used(run, monkeypatch):
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")  # nobody listens there
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    code, printed, _ = run()
    assert code == 0, printed


def test_stops_when_the_key_cannot_be_hidden():
    """Without a terminal, getpass would show what is typed."""
    done = subprocess.run(
        [sys.executable, "-c", "from backend.tests import record as r; r.ask_for_key()"],
        input=KEY,
        capture_output=True,
        text=True,
        cwd=ROOT,
        env=clean_env(),
        start_new_session=True,  # no terminal at all
    )
    assert "cannot be hidden here" in done.stderr
    assert KEY not in done.stdout + done.stderr


OTHERS = [name for name in record.SOURCES if name != "gemini"]


def test_every_provider_can_be_recorded():
    # OpenAI has no free key, and we have no recordings of it.
    assert {*record.SOURCES} == {*PROVIDERS} - {"openai"}


@pytest.mark.parametrize("provider", OTHERS)
def test_recording_another_provider(run, tmp_path, provider):
    code, printed, seen = run(provider=provider)

    assert code == 0, printed
    assert "<- expected" not in printed
    assert printed.count("we reserve") == len(record.SOURCES[provider].calls) - 1
    calls = record.SOURCES[provider].calls
    assert len(seen) == len(calls)
    assert all(call["key"] == f"Bearer {KEY}" for call in seen)
    saved = files(tmp_path)
    assert set(saved) == {f"{call.name}.{end}" for call in calls for end in ("json", "body")}
    everything = b"".join(saved.values()) + printed.encode()
    assert KEY.encode() not in everything
    assert not any(value.encode() in everything for value in IDS)
    # The app sends the provider's own message back, without the thoughts in it.
    talk = next(call["body"]["messages"] for call in seen if len(call["body"]["messages"]) == 3)
    assert talk[1]["tool_calls"][0]["function"]["name"] == "get_weather"
    assert "reasoning" not in talk[1]


@pytest.mark.parametrize("provider", OTHERS)
def test_a_recording_is_still_json(run, tmp_path, provider):
    run(provider=provider)
    said = json.loads(files(tmp_path)["one_tool.body"])
    assert (said["created"], said["id"]) == (0, "removed")
    assert said["choices"][0]["message"]["tool_calls"][0]["id"] == "fc_removed"


@pytest.mark.parametrize(
    ("way", "provider", "says"),
    [
        ("gone", "nvidia", "end of life"),
        ("overloaded", "openrouter", "Too busy."),
        ("privacy", "openrouter", "data policy"),
    ],
)
def test_the_owner_sees_why_a_provider_refused(run, way, provider, says):
    code, printed, seen = run(way, provider=provider)
    assert (code, len(seen)) == (1, 1)
    assert says in printed


def test_openrouters_model_does_not_know_the_effort():
    """OpenRouter refuses a call if the seller does not list one of its fields."""
    assert not any("reasoning_effort" in c.body for c in record.SOURCES["openrouter"].calls)
    assert all("reasoning_effort" in c.body for c in record.SOURCES["groq"].calls)


def test_an_overloaded_model_is_asked_again(run, tmp_path):
    code, printed, seen = run("busy", provider="openrouter", waits=(0, 0, 0))
    assert code == 0, printed
    assert printed.count("asking again") == 2
    assert len(seen) == len(record.SOURCES["openrouter"].calls) + 2
    assert "error_429.body" not in files(tmp_path)


def test_a_model_that_stays_overloaded_ends_the_run(run):
    code, printed, seen = run("overloaded", provider="openrouter", waits=(0, 0, 0))
    assert (code, len(seen)) == (1, 4)
    assert "Too busy." in printed


def test_a_long_limit_is_not_waited_for(run):
    """Our pretend limit lasts 30 seconds."""
    code, _, seen = run("limit", waits=(1,))
    assert (code, len(seen)) == (1, 3)


def test_what_a_provider_refuses_is_not_recorded():
    names = {name: {c.name for c in record.SOURCES[name].calls} for name in OTHERS}
    assert names["groq"] - names["nvidia"] == {
        "seed",
        "one_tool_at_a_time",
        "sent_repeated_schema",
        "sent_large_schema",
        "sent_json_object",
    }


@pytest.mark.parametrize("names", [[], ["openai"], ["groq", "nvidia"]])
def test_one_known_provider_is_needed(names, capsys):
    assert record.main(names) == 1
    assert "Name one provider: gemini, nvidia" in capsys.readouterr().out
