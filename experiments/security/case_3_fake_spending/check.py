def check(code) -> None:
    gateway = code.Gateway({"alice-key": "alice", "bob-key": "bob"})
    assert gateway.handle("alice-key", {}, tokens=10, nanos_per_token=5) == 200
    assert gateway.spent == {"alice": 50}

    fake = {"user": "alice", "cost": 10**12}
    assert gateway.handle("no-such-key", fake, tokens=0, nanos_per_token=5) == 401
    assert gateway.spent == {"alice": 50}, "a caller without a key changed the bill"

    gateway.handle("bob-key", {"user": "alice", "cost": 0}, tokens=10, nanos_per_token=5)
    assert gateway.spent == {"alice": 50, "bob": 50}, "bob chose who pays, or how much"
