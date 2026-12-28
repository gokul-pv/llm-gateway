"""The key is hashed and sent separately, so the database only sees a value."""

import hashlib
import sqlite3


def find_account(db: sqlite3.Connection, token: str) -> tuple | None:
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    return db.execute("SELECT name FROM accounts WHERE token_hash = ?", (token_hash,)).fetchone()
