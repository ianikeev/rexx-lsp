# SPDX-License-Identifier: GPL-3.0-or-later
"""Completion tests."""

from __future__ import annotations

from rexx_lsp.completion import completions_for


def _labels(items):
    return [item.label for item in items]


def test_directive_completion_from_prefix():
    text = "::cl\n"
    items = completions_for(text, (0, len("::cl")))
    labels = _labels(items)
    assert "::CLASS" in labels


def test_directive_options_completion():
    text = "::method x pu\n"
    items = completions_for(text, (0, len("::method x pu")))
    labels = _labels(items)
    assert "PUBLIC" in labels


def test_keyword_completion():
    text = "sa\n"
    items = completions_for(text, (0, len("sa")))
    labels = _labels(items)
    assert "SAY" in labels


def test_builtin_completion():
    text = "sub\n"
    items = completions_for(text, (0, len("sub")))
    labels = _labels(items)
    assert "SUBSTR" in labels
