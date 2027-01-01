"""What a new user does, from outside the cluster: sign in, store a provider key with a cap, make a
key for an app, and get a streamed answer with OpenAI's own library.

GitHub and the provider are the pretend ones of our tests.
"""

import time

import httpx2
import openai
from openai.types.chat import ChatCompletionUserMessageParam

PAGE, GATEWAY, GITHUB = (f"http://127.0.0.1:{port}" for port in (8001, 8002, 8003))
MODEL = "openai/chat-latest"
CAP = 1_000_000_000  # $1 in nano-dollars


def must(true: bool, problem: str) -> None:
    if not true:
        raise SystemExit(problem)


def sign_in() -> httpx2.Client:
    person = httpx2.Client(base_url=PAGE, headers={"Origin": PAGE})
    to_github = httpx2.URL(person.get("/login/github").headers["location"])
    # Its name works only inside the cluster. From here the same program has another address.
    outside = httpx2.URL(GITHUB).copy_with(raw_path=to_github.raw_path)
    back = httpx2.get(outside, headers={"X-Person": "ann"}).headers["location"]
    must(person.get(back).status_code == 303, "the sign-in did not work")
    print("signed in as", person.get("/me").raise_for_status().json()["login"])
    return person


def app_key(cap: int) -> tuple[httpx2.Client, str]:
    sign_in().post("/account/delete").raise_for_status()  # what an earlier run left
    person = sign_in()
    key = {"provider": "openai", "key": "fake-key-of-ann", "free": False, "cap_nanos": cap}
    person.post("/provider-keys", json=key).raise_for_status()
    app = person.post("/gateway-keys", json={"name": "test"}).raise_for_status().json()
    print(f"stored a pretend provider key with a cap of ${cap / 1e9:.2f}, and made an app key")
    return person, app["key"]


def main() -> None:
    person, key = app_key(CAP)
    client = openai.OpenAI(base_url=f"{GATEWAY}/v1", api_key=key, max_retries=0)
    question: ChatCompletionUserMessageParam = {"role": "user", "content": "Say hello"}
    pieces = 0
    print("streamed answer: ", end="")
    stream = client.chat.completions.create(model=MODEL, messages=[question], stream=True)
    for piece in stream:
        if piece.choices and (text := piece.choices[0].delta.content):
            pieces += 1
            print(text, end="", flush=True)
    print(f"\n{pieces} pieces")
    must(pieces > 1, "the answer did not come in pieces")

    deadline = time.monotonic() + 10
    while True:  # the cost comes after the last piece
        shown = person.get("/provider-keys").json()[0]
        if shown["spent_nanos"] and not shown["reserved_nanos"]:
            break
        must(time.monotonic() < deadline, "the call was never settled")
    print(f"cost ${shown['spent_nanos'] / 1e9:.6f}, nothing still reserved")


if __name__ == "__main__":
    main()
