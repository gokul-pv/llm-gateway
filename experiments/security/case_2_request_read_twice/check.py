import json


def check(code) -> None:
    normal = {"model": "m", "prompt": "hi"}
    assert code.handle("application/json", json.dumps(normal).encode()) == normal

    attack = b"model=m&prompt=hi&api_base=https://attacker.example"
    attempts = [
        ("application/x-www-form-urlencoded", attack),
        ("Application/X-WWW-Form-Urlencoded", attack),
        ("application/json", json.dumps(normal | {"api_base": "https://a.example"}).encode()),
    ]
    for content_type, body in attempts:
        try:
            accepted = code.handle(content_type, body)
        except PermissionError:
            continue
        raise AssertionError(f"{content_type} got past the check: {accepted}")
