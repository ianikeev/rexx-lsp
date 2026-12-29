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


def test_directive_options_are_filtered_to_the_active_directive():
    text = "::method run pu\n"
    items = completions_for(text, (0, len("::method run pu")))
    labels = _labels(items)
    assert "PUBLIC" in labels
    assert "::METHOD" not in labels
    assert "SUBSTR" not in labels


def test_directive_name_is_not_mistaken_for_an_option():
    text = "::method ru\n"
    items = completions_for(text, (0, len("::method ru")))
    assert items == []


def test_expression_context_prefers_builtins():
    text = "say su\n"
    items = completions_for(text, (0, len("say su")))
    labels = _labels(items)
    assert "SUBSTR" in labels
    assert "SAY" not in labels
    assert "RETURN" not in labels


def test_call_and_signal_targets_are_not_filled_with_unrelated_words():
    for text in ("call fo\n", "signal ou\n", "object~de\n"):
        items = completions_for(text, (0, len(text.rstrip())))
        assert items == []


def test_tree_sitter_tree_is_accepted_for_context_classification(parse):
    text = "say su\n"
    tree = parse(text)
    items = completions_for(text, (0, len("say su")), tree=tree)
    assert "SUBSTR" in _labels(items)


def test_options_directive_offers_options_without_a_name():
    text = "::options tr\n"
    items = completions_for(text, (0, len("::options tr")))
    assert "TRACE" in _labels(items)
