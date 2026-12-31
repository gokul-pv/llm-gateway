"""Sends calls until it is stopped, and then says how they ended. For update.sh.

The first line it prints is "ready". Whether a call is a stream takes turns.
"""

import signal
import threading
import time
from collections import Counter

import openai

from deploy.kind.first_call import GATEWAY, MODEL, app_key

ended: Counter[str] = Counter()
stop = threading.Event()


def call_again_and_again(key: str) -> None:
    question = {"role": "user", "content": "Say hello"}
    while not stop.is_set():
        for stream in (True, False):
            try:
                # A new connection for each call, so that new copies get their share too.
                with openai.OpenAI(base_url=f"{GATEWAY}/v1", api_key=key, max_retries=0) as client:
                    answer = client.chat.completions.create(
                        model=MODEL, messages=[question], stream=stream, max_tokens=16
                    )
                    if stream:
                        for _ in answer:
                            pass
                ended["answered"] += 1
            except openai.APIStatusError as problem:
                ended[str(problem.status_code)] += 1
            except openai.APIError as problem:
                ended[type(problem).__name__] += 1
        time.sleep(0.2)


def main() -> None:
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    key = app_key(cap=1_000_000_000_000)[1]
    callers = [threading.Thread(target=call_again_and_again, args=(key,)) for _ in range(3)]
    for caller in callers:
        caller.start()
    print("ready", flush=True)
    for caller in callers:
        caller.join()
    print("calls:", ", ".join(f"{number} {how}" for how, number in ended.most_common()))


if __name__ == "__main__":
    main()
