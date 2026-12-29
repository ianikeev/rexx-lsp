"""Tests for incremental Tree-sitter parsing."""

from lsprotocol import types
from tree_sitter import Parser

from rexx_lsp.server import _parse_incrementally


class RecordingParser:
    """Record the old tree supplied to each parse operation."""

    def __init__(self, parser):
        self.parser = parser
        self.old_trees = []

    def parse(self, source, old_tree=None):
        self.old_trees.append(old_tree)
        return self.parser.parse(source, old_tree)


def test_incremental_parse_reuses_previous_tree(language):
    parser = Parser(language)

    original = "say 'old'\n"
    old_tree = parser.parse(original.encode("utf-8"))

    recording_parser = RecordingParser(parser)

    
    change = types.TextDocumentContentChangePartial(
        range=types.Range(
            start=types.Position(line=0, character=5),
            end=types.Position(line=0, character=8),
        ),
        text="new",
    )
    new_tree, new_text = _parse_incrementally(
        recording_parser,
        old_tree,
        original,
        [change],
    )

    assert new_text == "say 'new'\n"

    # This is the important assertion:
    # parser.parse() received the previous tree, not None.
    assert len(recording_parser.old_trees) == 1
    assert recording_parser.old_trees[0] is old_tree

    # The resulting tree is valid.
    assert not new_tree.root_node.has_error

    # Compare against an independent full parse.
    fresh_parser = Parser(language)
    fresh_tree = fresh_parser.parse(new_text.encode("utf-8"))

    assert str(new_tree.root_node) == str(fresh_tree.root_node)
