# SPDX-License-Identifier: GPL-3.0-or-later
"""Go-to-definition over routines, methods, attributes and labels."""

from __future__ import annotations

from rexx_lsp.analysis import definition_at, definitions_at, word_at

from conftest import CLIENT_TEXT


def test_word_at_simple_name():
    text = "  call foo\n"
    assert word_at(text, (0, 7)) == "foo"


def test_word_at_compound_variable():
    text = "  x = queue.pfx.1\n"
    assert word_at(text, (0, 9)) == "queue.pfx.1"


def test_word_at_out_of_range():
    assert word_at("say 1\n", (5, 0)) == ""


def test_definition_of_routine(parse):
    tree = parse(CLIENT_TEXT)
    locs = definitions_at(tree, CLIENT_TEXT, "foo", "file:///a.rex")
    assert len(locs) == 1
    assert locs[0].uri == "file:///a.rex"
    # the definition line contains ::routine FOO (line 11, 0-based)
    assert locs[0].range.start.line == 11


def test_definition_of_label(parse):
    tree = parse(CLIENT_TEXT)
    locs = definitions_at(tree, CLIENT_TEXT, "outer", "file:///a.rex")
    assert len(locs) == 1


def test_definition_of_method_via_message_send(parse):
    tree = parse(CLIENT_TEXT)
    locs = definitions_at(tree, CLIENT_TEXT, "init", "file:///a.rex")
    assert len(locs) == 1


def test_definition_is_case_insensitive(parse):
    tree = parse(CLIENT_TEXT)
    assert definitions_at(tree, CLIENT_TEXT, "FOO", "file:///a.rex")
    assert definitions_at(tree, CLIENT_TEXT, "fOo", "file:///a.rex")


def test_unknown_word_yields_nothing(parse):
    tree = parse(CLIENT_TEXT)
    assert definitions_at(tree, CLIENT_TEXT, "nosuchword", "file:///a.rex") == []

def test_definition_of_class_reference(parse):
    text = """\
::CLASS BuildConfig
::METHOD init
::METHOD isValid

config = .BuildConfig~new()
"""
    tree = parse(text)
    point = (4, text.splitlines()[4].index("BuildConfig") + 2)

    locs = definition_at(tree, text, point, "file:///a.rexx")

    assert len(locs) == 1
    assert locs[0].range.start.line == 0


def test_definition_of_method_message_send(parse):
    text = """\
::CLASS BuildConfig
::METHOD isValid
    return 1

config = .BuildConfig~new()
config~isValid()
"""
    tree = parse(text)
    point = (5, text.splitlines()[5].index("isValid") + 2)

    locs = definition_at(tree, text, point, "file:///a.rexx")

    assert len(locs) == 1
    assert locs[0].range.start.line == 1


def test_definition_of_new_without_source_declaration(parse):
    text = """\
::CLASS BuildConfig
config = .BuildConfig~new()
"""
    tree = parse(text)
    point = (1, text.splitlines()[1].index("new") + 1)

    locs = definition_at(tree, text, point, "file:///a.rexx")

    assert locs == []
