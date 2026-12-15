"""Independent verifier: positive regressions and false-positive controls.

No checkout or user project code is executed. Cases are original synthetic tests.
"""
from __future__ import annotations

import pytest

from autofix_os.github.cross_file_verifier import verify_python_contract

ORIGINAL = 'def fetch():\n    return "hello"\n'
DICT = 'def fetch():\n    return {"value": "hello"}\n'
CALLER = 'from src.helper import fetch\n\ndef render():\n    return fetch().upper()\n'


def verify(
    base: str = ORIGINAL,
    head: str = DICT,
    caller: str = CALLER,
    changed_line: int = 2,
    related_line: int = 4,
):
    return verify_python_contract(
        changed_path="src/helper.py",
        changed_symbol="fetch",
        changed_line=changed_line,
        base_source=base,
        head_source=head,
        caller_source=caller,
        caller_line=related_line,
    )


@pytest.mark.parametrize(("head","method"), [
    (DICT, "upper"),
    ('def fetch():\n    return [1, 2]\n', "lower"),
    ('def fetch():\n    return 42\n', "strip"),
    ('def fetch():\n    return None\n', "startswith"),
])
def test_literal_return_regression_with_specific_caller(
    head: str, method: str,
) -> None:
    caller = CALLER.replace(".upper()", f".{method}()")
    result = verify(head=head, caller=caller)
    assert result.status == "static_contract_evidence"
    assert result.kind == "literal-return-method-incompatibility"
    assert "changed from a str literal" in result.explanation


def test_required_argument_regression() -> None:
    result = verify(
        head='def fetch(required):\n    return "hello"\n',
        changed_line=1,
        caller='from src.helper import fetch\n\ndef render():\n    return fetch()\n',
    )
    assert result.kind == "required-argument-regression"
    assert result.status == "static_contract_evidence"


@pytest.mark.parametrize(("base","head","caller","changed_line"), [
    (ORIGINAL, ORIGINAL, CALLER, 2),  # no change
    (DICT, DICT, CALLER, 2),  # issue already present
    (ORIGINAL, DICT, 'from src.helper import fetch\n\ndef render():\n    return "hi".upper()\n', 2),
    (ORIGINAL, DICT, 'from src.helper import fetch as get\n\ndef render():\n    return get().upper()\n', 2),
    (ORIGINAL, DICT, 'from src.helper import fetch\n\ndef render():\n    fetch = lambda: "hi"\n    return fetch().upper()\n', 2),
    (ORIGINAL, 'def fetch():\n    return factory()\n', CALLER, 2),
    (ORIGINAL, 'def fetch(required=1):\n    return "hello"\n',
     'from src.helper import fetch\n\ndef render():\n    return fetch()\n', 1),
    (ORIGINAL, 'def fetch(required):\n    return "hello"\n',
     'from src.helper import fetch\n\ndef render():\n    return fetch(1)\n', 1),
    (ORIGINAL, DICT, 'from src.helper import fetch\n\ndef render():\n    return fetch()["value"]\n', 2),
    (ORIGINAL, 'def fetch():\n    return 23 if unknown else "hello"\n', CALLER, 2),
])
def test_no_false_static_confirmation(
    base: str, head: str, caller: str, changed_line: int,
) -> None:
    result = verify(base, head, caller, changed_line)
    assert result.status == "unverified"
    assert not result.explanation


def test_wrong_changed_line_not_accepted() -> None:
    result = verify(changed_line=1)
    assert result.status == "unverified"


def test_wrong_caller_line_not_accepted() -> None:
    result = verify(related_line=3)
    assert result.status == "unverified"



def test_relative_import_is_supported_only_with_matching_caller_path() -> None:
    caller = 'from .helper import fetch\n\ndef render():\n    return fetch().upper()\n'
    accepted = verify_python_contract(
        changed_path="src/widget/helper.py", changed_symbol="fetch",
        changed_line=2, base_source=ORIGINAL, head_source=DICT,
        caller_source=caller, caller_line=4, caller_path="src/widget/caller.py",
    )
    assert accepted.status == "static_contract_evidence"
    refused = verify_python_contract(
        changed_path="src/other/helper.py", changed_symbol="fetch",
        changed_line=2, base_source=ORIGINAL, head_source=DICT,
        caller_source=caller, caller_line=4, caller_path="src/widget/caller.py",
    )
    assert refused.status == "unverified"


@pytest.mark.parametrize(("base","head","caller","changed_line"), [
    (
        'def fetch(required):\n    return "hello"\n',
        'def fetch(required):\n    return {"value": "hello"}\n',
        CALLER, 2,  # caller fetch() was already invalid against base
    ),
    (
        'def fetch(x, optional=1):\n    return "hello"\n',
        'def fetch(x, optional, new_required):\n    return "hello"\n',
        'from src.helper import fetch\n\ndef render():\n    return fetch(1, 2, 3)\n',
        1,  # caller already supplies too many args to base
    ),
    (
        ORIGINAL,
        DICT,
        'from src.helper import fetch\n'
        'def fetch():\n    return "another"\n'
        'def render():\n    return fetch().upper()\n',
        2,  # local declaration shadows import
    ),
    (
        ORIGINAL,
        DICT,
        'from src.helper import fetch\n'
        'from other.module import fetch\n'
        'def render():\n    return fetch().upper()\n',
        2,  # second import shadows target
    ),
])
def test_preexisting_invalid_call_or_shadowed_name_not_verified(
    base: str, head: str, caller: str, changed_line: int,
) -> None:
    evidence = verify_python_contract(
        changed_path="src/helper.py",
        changed_symbol="fetch",
        changed_line=changed_line,
        base_source=base,
        head_source=head,
        caller_source=caller,
        caller_line=len(caller.splitlines()),
    )
    assert evidence.status == "unverified"
