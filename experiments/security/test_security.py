"""One shared check for each incident: it must fail on the vulnerable code and
pass on the fixed code. The incidents are explained in
docs/security/lessons-from-incidents.md.
"""

import importlib
from pathlib import Path

import pytest

CASES = sorted(folder.name for folder in Path(__file__).parent.glob("case_*"))


def load(case: str, module: str):
    return importlib.import_module(f"experiments.security.{case}.{module}")


@pytest.mark.parametrize("case", CASES)
def test_the_check_catches_the_vulnerable_code(case):
    with pytest.raises(AssertionError):
        load(case, "check").check(load(case, "vulnerable"))


@pytest.mark.parametrize("case", CASES)
def test_the_fixed_code_passes_the_same_check(case):
    load(case, "check").check(load(case, "fixed"))


def test_there_are_five_cases():
    assert len(CASES) == 5
