"""Proves that a failing test blocks a merge. Never merge this branch."""


def test_this_must_fail():
    raise AssertionError("this failure is on purpose")
