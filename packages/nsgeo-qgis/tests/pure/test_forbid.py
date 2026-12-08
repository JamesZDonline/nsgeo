"""`plugin_testing.forbid`, the QGIS tier's modal guard, on plain classes.

The guard in `tests/qgis/conftest.py` forbids each blocking Qt call by name.
A name the class lacks is skipped only for `exec_`, which PyQt6 dropped; any
other missing name is a misspelled entry, which would forbid nothing, so it
fails loudly instead (#54).
"""

from __future__ import annotations

import pytest
from plugin_testing import forbid


class Box:
    @staticmethod
    def question() -> str:
        return "asked"


def test_a_forbidden_call_raises_with_the_reason(monkeypatch):
    forbid(monkeypatch, Box, "question", reason="no modals here")
    with pytest.raises(AssertionError, match=r"no modals here: Box\.question\('x',\)"):
        Box.question("x")


def test_a_misspelled_name_is_an_error_not_a_skip(monkeypatch):
    with pytest.raises(AssertionError, match="Box has no 'questoin'"):
        forbid(monkeypatch, Box, "questoin")


def test_only_exec_underscore_may_be_missing(monkeypatch):
    # PyQt6 has no `exec_`; the guard lists it for PyQt5.
    forbid(monkeypatch, Box, "exec_")
    assert not hasattr(Box, "exec_")
