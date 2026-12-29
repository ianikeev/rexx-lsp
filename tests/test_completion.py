# SPDX-License-Identifier: GPL-3.0-or-later
"""Completion tests."""

from __future__ import annotations

from rexx_lsp.completion import completion_context, completions_for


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



def test_call_completion_uses_routines_declared_in_the_document(parse):
    text = "::routine helper\n  return 1\n::routine caller\n  call \n"
    tree = parse(text)
    items = completions_for(text, (3, len("  call ")), tree=tree)
    labels = _labels(items)
    assert "helper" in labels
    assert "caller" in labels
    assert "SAY" not in labels


def test_signal_completion_uses_labels_in_the_active_scope(parse):
    text = (
        "::routine first\nfirst_label:\n  return 1\n"
        "::routine second\nsecond_label:\n  signal sec\n"
    )
    tree = parse(text)
    items = completions_for(text, (5, len("  signal sec")), tree=tree)
    labels = _labels(items)
    assert "second_label" in labels
    assert "first_label" not in labels


def test_method_completion_uses_inferred_receiver_class(parse):
    text = (
        "::class Account\n::method deposit\n  return 1\n"
        "::class Other\n::method destroy\n  return 1\n"
        "::routine caller\n  account = .Account~new()\n  account~dep\n"
    )
    tree = parse(text)
    items = completions_for(text, (8, len("  account~dep")), tree=tree)
    labels = _labels(items)
    assert "deposit" in labels
    assert "destroy" not in labels


def test_class_literal_method_completion_uses_declared_class(parse):
    text = (
        "::class Account\n::method deposit\n  return 1\n"
        "::class Other\n::method destroy\n  return 1\n"
        "::routine caller\n  .Account~dep\n"
    )
    tree = parse(text)
    items = completions_for(text, (7, len("  .Account~dep")), tree=tree)
    labels = _labels(items)
    assert "deposit" in labels
    assert "destroy" not in labels


def test_annotate_completion_uses_symbols_of_the_selected_kind(parse):
    text = (
        "::class Account\n::method init\n  return 1\n"
        "::routine helper\n  return 1\n"
        "::annotate class Acc\n"
    )
    tree = parse(text)
    items = completions_for(text, (5, len("::annotate class Acc")), tree=tree)
    labels = _labels(items)
    assert "Account" in labels
    assert "helper" not in labels


def test_condition_handler_is_not_treated_as_routine_or_label_reference():
    for text in ("call on error", "call off error", "signal on syntax", "signal value x"):
        assert completion_context(None, text, (0, len(text)))[0] == "general"
