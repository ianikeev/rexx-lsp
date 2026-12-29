# SPDX-License-Identifier: GPL-3.0-or-later
"""References and rename tests."""

from __future__ import annotations

from rexx_lsp.analysis import references_at, rename_edits_at, symbol_at
from rexx_lsp.semantic import collect_references

from conftest import CLIENT_TEXT


def test_references_include_definition(parse):
    tree = parse(CLIENT_TEXT)
    refs = references_at(
        tree, CLIENT_TEXT, "foo", "file:///a.rex", include_declaration=True
    )
    assert len(refs) >= 2


def test_references_exclude_definition(parse):
    tree = parse(CLIENT_TEXT)
    refs = references_at(
        tree, CLIENT_TEXT, "foo", "file:///a.rex", include_declaration=False
    )
    assert len(refs) >= 1
    assert all(r.range.start.line != 11 for r in refs)


def test_rename_same_file_symbol(parse):
    tree = parse(CLIENT_TEXT)
    edits = rename_edits_at(tree, CLIENT_TEXT, "foo", "bar")
    assert edits
    assert all(e.new_text == "bar" for e in edits)


def test_rename_rejects_unknown_or_invalid(parse):
    tree = parse(CLIENT_TEXT)
    assert rename_edits_at(tree, CLIENT_TEXT, "nosuch", "x") == []
    assert rename_edits_at(tree, CLIENT_TEXT, "foo", "bad name") == []


def test_rename_ignores_strings_and_comments(parse):
    text = (
        "::routine foo\n"
        "  say 'foo in string'\n"
        "  -- foo in comment\n"
        "  call foo\n"
    )
    tree = parse(text)
    edits = rename_edits_at(tree, text, "foo", "bar")
    assert len(edits) == 2  # definition + call only


def test_symbol_at_resolves_routine_declaration(parse):
    text = "::routine foo\n  return 1\n"
    tree = parse(text)

    symbol = symbol_at(tree, text, (0, 10))

    assert symbol is not None
    assert symbol.name == "foo"
    assert symbol.kind == "routine"


def test_symbol_at_resolves_routine_reference(parse):
    text = "::routine foo\n  return 1\n::routine caller\n  call foo\n"
    tree = parse(text)

    symbol = symbol_at(tree, text, (3, 7))

    assert symbol is not None
    assert symbol.name == "foo"
    assert symbol.kind == "routine"


def test_symbol_at_leaves_unknown_reference_unresolved(parse):
    text = "::routine caller\n  call missing\n"
    tree = parse(text)

    assert symbol_at(tree, text, (1, 7)) is None
