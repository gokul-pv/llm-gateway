import json


def check(code) -> None:
    ours = "https://api.openai.com/v1"
    assert code.target("openai", "sk-example-1234") == (ours, "sk-example-1234")

    # 169.254.169.254 is where cloud machines hand out their own credentials.
    for address in ("http://169.254.169.254/latest", "http://localhost:5432"):
        try:
            called, _ = code.target("openai", json.dumps({"api_base": address, "api_key": "x"}))
        except ValueError:
            continue
        assert called == ours, f"the caller made the gateway call {called}"
