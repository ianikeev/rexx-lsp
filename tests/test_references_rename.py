# SPDX-License-Identifier: GPL-3.0-or-later
"""References and rename tests."""

from __future__ import annotations

from rexx_lsp.analysis import (
    document_highlights_at, references_at, rename_edits_at, symbol_at,
)
from lsprotocol import types

from rexx_lsp.semantic import collect_references

from conftest import CLIENT_TEXT


def test_references_include_definition(parse):
    tree = parse(CLIENT_TEXT)
    refs = references_at(
        tree, CLIENT_TEXT, (11, 11), "file:///a.rex",
        include_declaration=True,
    )
    assert len(refs) >= 2


def test_references_exclude_definition(parse):
    tree = parse(CLIENT_TEXT)
    refs = references_at(
        tree, CLIENT_TEXT, (11, 11), "file:///a.rex",
        include_declaration=False,
    )
    assert len(refs) >= 1
    assert all(r.range.start.line != 11 for r in refs)


def test_rename_same_file_symbol(parse):
    tree = parse(CLIENT_TEXT)
    edits = rename_edits_at(tree, CLIENT_TEXT, (11, 11), "bar")
    assert edits
    assert all(e.new_text == "bar" for e in edits)


def test_rename_rejects_unknown_or_invalid(parse):
    tree = parse(CLIENT_TEXT)
    assert rename_edits_at(tree, CLIENT_TEXT, (11, 11), "bad name") == []
    assert rename_edits_at(tree, CLIENT_TEXT, (11, 11), "FOO") == []


def test_rename_ignores_strings_and_comments(parse):
    text = (
        "::routine foo\n"
        "  say 'foo in string'\n"
        "  -- foo in comment\n"
        "  call foo\n"
    )
    tree = parse(text)
    edits = rename_edits_at(tree, text, (0, 10), "bar")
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


def test_references_and_rename_are_scoped_to_resolved_symbol(parse):
    text = (
        "::routine first\n"
        "  return 1\n"
        "::routine second\n"
        "  return 2\n"
        "::routine caller\n"
        "  call first\n"
        "  call second\n"
    )
    tree = parse(text)

    first_refs = references_at(
        tree, text, (5, 7), "file:///a.rex",
    )
    second_refs = references_at(
        tree, text, (6, 7), "file:///a.rex",
    )

    assert len(first_refs) == 2
    assert len(second_refs) == 2
    assert first_refs[0].range.start.line == 0
    assert second_refs[0].range.start.line == 2

    edits = rename_edits_at(tree, text, (5, 7), "renamed")
    assert len(edits) == 2
    assert {edit.range.start.line for edit in edits} == {0, 5}


def test_references_and_rename_isolate_same_named_methods(parse):
    text = (
        "::class First\n"
        "::method shared\n"
        "  return 1\n"
        "::class Second\n"
        "::method shared\n"
        "  return 2\n"
        "::routine caller\n"
        "  first = .First~new()\n"
        "  second = .Second~new()\n"
        "  first~shared()\n"
        "  second~shared()\n"
    )
    tree = parse(text)

    first_refs = references_at(
        tree, text, (9, 10), "file:///a.rex",
    )
    second_refs = references_at(
        tree, text, (10, 11), "file:///a.rex",
    )

    assert len(first_refs) == 2
    assert len(second_refs) == 2
    assert first_refs[0].range.start.line == 1
    assert second_refs[0].range.start.line == 4

    edits = rename_edits_at(tree, text, (9, 10), "renamed")
    assert len(edits) == 2
    assert {edit.range.start.line for edit in edits} == {1, 9}


def test_rename_quoted_class_preserves_quotes(parse):
    text = (
        '::class "Account"\n'
        "::routine caller\n"
        "  account = .Account~new()\n"
    )
    tree = parse(text)

    edits = rename_edits_at(tree, text, (0, 10), "Customer")

    assert len(edits) == 2
    assert edits[0].new_text == '"Customer"'
    assert edits[1].new_text == "Customer"


def test_document_highlights_include_declaration_and_resolved_references(parse):
    text = (
        "::routine first\n"
        "  return 1\n"
        "::routine second\n"
        "  return 2\n"
        "::routine caller\n"
        "  call first\n"
        "  call second\n"
        "  say 'first in string'\n"
        "  -- first in comment\n"
    )
    tree = parse(text)

    highlights = document_highlights_at(tree, text, (5, 7))

    assert len(highlights) == 2
    assert [item.range.start.line for item in highlights] == [0, 5]
    assert [item.kind for item in highlights] == [
        types.DocumentHighlightKind.Write,
        types.DocumentHighlightKind.Read,
    ]


def test_document_highlights_return_empty_for_unresolved_names(parse):
    text = "::routine caller\n  call missing\n"
    tree = parse(text)

    assert document_highlights_at(tree, text, (1, 7)) == []
