import asyncpg
import pytest

from experiments.common import processes


def test_waits_while_postgres_is_starting(monkeypatch):
    """The first CI run failed here: the port was open, but Postgres refused work."""
    answers = [asyncpg.CannotConnectNowError("starting up")] * 2 + [None]

    def fake(url, command):
        if problem := answers.pop(0):
            raise problem

    monkeypatch.setattr(processes, "on_postgres", fake)
    processes.wait_for_postgres("unused")
    assert not answers


def test_gives_up_in_the_end(monkeypatch):
    def fake(url, command):
        raise asyncpg.CannotConnectNowError("starting up")

    monkeypatch.setattr(processes, "on_postgres", fake)
    with pytest.raises(asyncpg.CannotConnectNowError):
        processes.wait_for_postgres("unused", seconds=0.1)
