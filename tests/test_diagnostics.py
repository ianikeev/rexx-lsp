# SPDX-License-Identifier: GPL-3.0-or-later
"""tree-sitter based diagnostics."""

from __future__ import annotations

from rexx_lsp import analysis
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
    assert any(
        d.code in ("missing-token", "syntax-error") for d in diags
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
        d for d in diags if d.code == "syntax-error"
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



def test_error_diagnostic_has_stable_code_and_message(parse):
    text = "say 'ok'\nif then\n"
    tree = parse(text)

    diags = collect_diagnostics(tree, text)
    syntax = [d for d in diags if d.code == "syntax-error"]

    assert syntax
    assert all(d.message.startswith("Unexpected syntax") for d in syntax)


def test_missing_token_messages_are_user_facing():
    from rexx_lsp.analysis import _missing_token_message

    assert _missing_token_message("END") == "Expected END."
    assert _missing_token_message("THEN") == "Expected THEN."
    assert _missing_token_message("identifier") == "Expected an identifier."
    assert _missing_token_message("internal_rule") == "Expected a required token."


def test_structural_warning_has_stable_code(parse):
    text = "select\n  when x = 1 then say 'x'\nend\n"
    tree = parse(text)

    diags = collect_diagnostics(tree, text)
    warning = next(d for d in diags if d.severity.value == 2)

    assert warning.code == "select-without-otherwise"


def test_nested_error_nodes_produce_one_diagnostic(parse):
    for text in ("say 'x' ) ] }\n", "say 'unfinished\n"):
        tree = parse(text)
        diags = collect_diagnostics(tree, text)
        syntax = [d for d in diags if d.code == "syntax-error"]

        assert len(syntax) == 1, (text, syntax)


def test_independent_error_nodes_are_preserved(parse):
    text = "if then\nsay +\n"
    tree = parse(text)

    diags = collect_diagnostics(tree, text)
    syntax = [d for d in diags if d.code == "syntax-error"]

    assert len(syntax) == 2
    assert [d.range.start.line for d in syntax] == [0, 1]


def test_missing_token_is_preserved(parse):
    text = "say (1 + 2\n"
    tree = parse(text)

    diags = collect_diagnostics(tree, text)
    missing = [d for d in diags if d.code == "missing-token"]

    assert len(missing) == 1
    assert missing[0].message == "Expected ')'."


def test_incomplete_if_buffer_does_not_report_syntax_error(parse):
    text = "if a = 1 then\n"
    tree = parse(text)

    diags = collect_diagnostics(tree, text)

    assert not any(d.code == "syntax-error" for d in diags)
    assert not any(d.code == "missing-token" for d in diags)


def test_incomplete_expression_is_reported(parse):
    text = "say 1 +\n"
    tree = parse(text)

    diags = collect_diagnostics(tree, text)

    assert any(d.code == "syntax-error" for d in diags)


def test_incomplete_parenthesized_expression_reports_missing_token(parse):
    text = "say (1 + 2\n"
    tree = parse(text)

    diags = collect_diagnostics(tree, text)

    assert any(
        d.code == "missing-token" and d.message == "Expected ')'."
        for d in diags
    )


def test_interpreter_line_range_uses_utf16_with_non_bmp_characters():
    lines = analysis._Lines("say 'x'\nsay '😀'\n")

    result = lines.line_range(2)

    # Interpreter line 2 maps to LSP line 1.
    assert result.start.line == 1
    assert result.start.character == 0

    # The emoji occupies two UTF-16 code units.
    # "say '" + emoji + "'" = 5 + 2 + 1 = 8.
    assert result.end.line == 1
    assert result.end.character == 8


def test_interpreter_line_range_clamps_out_of_range_lines():
    lines = analysis._Lines("say 1\nsay 2\n")

    # A line number below 1 maps to the first source line.
    first = lines.line_range(0)
    assert first.start.line == 0
    assert first.end.line == 0

    # A line number beyond the document maps to the last source line.
    last = lines.line_range(99)
    assert last.start.line == 2
    assert last.start.character == 0
    assert last.end.line == 2
    assert last.end.character == 0
