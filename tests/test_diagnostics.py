# SPDX-License-Identifier: GPL-3.0-or-later
"""tree-sitter based diagnostics."""

from __future__ import annotations

from rexx_lsp.analysis import collect_diagnostics


def test_clean_document_has_no_diagnostics(parse):
    from conftest import CLEAN_CLASSIC

    tree = parse(CLEAN_CLASSIC)
    assert collect_diagnostics(tree, CLEAN_CLASSIC) == []


def test_missing_end_is_reported(parse):
    text = "do i = 1 to 3\nsay 'no end'\n"
    tree = parse(text)
    diags = collect_diagnostics(tree, text)
    assert diags, "an unterminated DO must produce at least one diagnostic"
    assert all(d.severity.value == 1 for d in diags)
    assert all(d.source == "rexx-lsp" for d in diags)
    assert any("missing" in d.message.lower() for d in diags) or any(
        "syntax error" in d.message.lower() for d in diags
    )


def test_garbage_is_reported_with_range(parse):
    text = "say 'ok'\nif then\nsay 1\n"
    tree = parse(text)
    diags = collect_diagnostics(tree, text)
    assert diags
    # the offending clause is on line 2 (0-based row 1)
    assert any(d.range.start.line == 1 for d in diags)


def test_diagnostics_sorted(parse):
    text = "if then\ndo i = 1\nsay x\n"
    tree = parse(text)
    diags = collect_diagnostics(tree, text)
    keys = [(d.range.start.line, d.range.start.character) for d in diags]
    assert keys == sorted(keys)


def test_select_without_otherwise_warns(parse):
    text = "select\n  when x = 1 then say 'x'\nend\n"
    tree = parse(text)
    diags = collect_diagnostics(tree, text)
    assert any("without OTHERWISE" in d.message for d in diags)
    assert any(d.severity.value == 2 for d in diags)  # warning


def test_diagnostic_range_uses_utf16_columns(parse):
    text = "say '😀'; if then\n"
    tree = parse(text)

    diags = collect_diagnostics(tree, text)

    syntax_error = next(
        d for d in diags if "syntax error" in d.message
    )
    assert syntax_error.range.start.line == 0
    assert syntax_error.range.start.character == 10
    assert syntax_error.range.end.line == 0
    assert syntax_error.range.end.character == 17


def test_syntax_only_excludes_structure_warnings(parse):
    text = "select\n  when x = 1 then say 'x'\nend\n"
    tree = parse(text)

    diags = collect_diagnostics(tree, text, include_warnings=False)

    assert diags == []
