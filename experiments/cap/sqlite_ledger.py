"""The reserve-and-settle rules on SQLite. See ledger.py for the explanation.

BEGIN IMMEDIATE takes SQLite's single write lock before reading, so two
processes can never check the same budget at the same moment.
"""

import asyncio
import contextlib
import sqlite3
import time
from collections.abc import Iterator

SCHEMA = """
PRAGMA journal_mode = WAL;
CREATE TABLE budgets (
    key_id TEXT PRIMARY KEY,
    cap_nanos INTEGER NOT NULL CHECK (cap_nanos >= 0),
    spent_nanos INTEGER NOT NULL DEFAULT 0 CHECK (spent_nanos >= 0),
    reserved_nanos INTEGER NOT NULL DEFAULT 0 CHECK (reserved_nanos >= 0)
);
CREATE TABLE reservations (
    request_id TEXT PRIMARY KEY,
    key_id TEXT NOT NULL REFERENCES budgets,
    amount_nanos INTEGER NOT NULL CHECK (amount_nanos >= 0),
    charged_nanos INTEGER,
    state TEXT NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'settled', 'expired')),
    created_at REAL NOT NULL
);
"""


class SqliteLedger:
    def __init__(self, path: str):
        self.path = path

    @contextlib.contextmanager
    def _locked(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.execute("COMMIT")
        finally:
            connection.close()  # an unfinished transaction is rolled back

    async def reserve(self, key_id: str, request_id: str, amount_nanos: int) -> bool:
        return await asyncio.to_thread(self._reserve, key_id, request_id, amount_nanos)

    async def settle(self, request_id: str, actual_nanos: int | None) -> None:
        await asyncio.to_thread(self._settle, request_id, actual_nanos)

    async def expire(self, older_than_seconds: float) -> None:
        await asyncio.to_thread(self._expire, older_than_seconds)

    def _reserve(self, key_id: str, request_id: str, amount: int) -> bool:
        with self._locked() as db:
            changed = db.execute(
                "UPDATE budgets SET reserved_nanos = reserved_nanos + ?1 "
                "WHERE key_id = ?2 AND spent_nanos + reserved_nanos + ?1 <= cap_nanos",
                (amount, key_id),
            ).rowcount
            if changed:
                db.execute(
                    "INSERT INTO reservations (request_id, key_id, amount_nanos, created_at) "
                    "VALUES (?, ?, ?, ?)",
                    (request_id, key_id, amount, time.time()),
                )
            return bool(changed)

    def _settle(self, request_id: str, actual: int | None) -> None:
        with self._locked() as db:
            sql = "SELECT * FROM reservations WHERE request_id = ? AND state = 'open'"
            row = db.execute(sql, (request_id,)).fetchone()
            if row:
                self._close(db, row, "settled", row["amount_nanos"] if actual is None else actual)

    def _expire(self, older_than_seconds: float) -> None:
        with self._locked() as db:
            sql = "SELECT * FROM reservations WHERE state = 'open' AND created_at < ?"
            for row in db.execute(sql, (time.time() - older_than_seconds,)).fetchall():
                self._close(db, row, "expired", row["amount_nanos"])

    @staticmethod
    def _close(db: sqlite3.Connection, row: sqlite3.Row, state: str, charged: int) -> None:
        db.execute(
            "UPDATE reservations SET state = ?, charged_nanos = ? WHERE request_id = ?",
            (state, charged, row["request_id"]),
        )
        db.execute(
            "UPDATE budgets SET reserved_nanos = reserved_nanos - ?, spent_nanos = spent_nanos + ? "
            "WHERE key_id = ?",
            (row["amount_nanos"], charged, row["key_id"]),
        )

    async def create(self, key_id: str, cap_nanos: int) -> None:
        connection = sqlite3.connect(self.path)
        connection.executescript(SCHEMA)
        connection.execute(
            "INSERT INTO budgets (key_id, cap_nanos) VALUES (?, ?)", (key_id, cap_nanos)
        )
        connection.commit()
        connection.close()

    async def budget(self, key_id: str) -> dict:
        with self._locked() as db:
            return dict(db.execute("SELECT * FROM budgets WHERE key_id = ?", (key_id,)).fetchone())
