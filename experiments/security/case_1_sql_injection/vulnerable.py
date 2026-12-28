"""The caller's key is pasted into the command, so it can change the command."""

import sqlite3


def find_account(db: sqlite3.Connection, token: str) -> tuple | None:
    return db.execute(f"SELECT name FROM accounts WHERE token = '{token}'").fetchone()
