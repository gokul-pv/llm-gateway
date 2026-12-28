import hashlib
import sqlite3


def check(code) -> None:
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE accounts (name TEXT, token TEXT, token_hash TEXT)")
    db.execute("CREATE TABLE provider_keys (secret TEXT)")
    good = "good-token"
    row = ("alice", good, hashlib.sha256(good.encode()).hexdigest())
    db.execute("INSERT INTO accounts VALUES (?, ?, ?)", row)
    db.execute("INSERT INTO provider_keys VALUES ('stored-provider-key')")

    assert code.find_account(db, good) == ("alice",)
    assert code.find_account(db, "wrong") is None
    assert code.find_account(db, "' OR '1'='1") is None, "logged in without a key"
    steal = "' UNION SELECT secret FROM provider_keys --"
    assert code.find_account(db, steal) is None, "read a provider key from another table"
