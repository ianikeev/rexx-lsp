# SPDX-License-Identifier: GPL-3.0-or-later
"""Focused tests for signature-help argument indexing."""

from rexx_lsp.analysis import _count_top_level_commas


def test_count_top_level_commas_ignores_nested_expressions():
    assert _count_top_level_commas("one, (two, three), four") == 2


def test_count_top_level_commas_ignores_quoted_commas():
    assert _count_top_level_commas("'one,two', \"three,four\", five") == 2


def test_count_top_level_commas_handles_doubled_quotes():
    assert _count_top_level_commas("'one,''two,three''', four") == 1
