# SPDX-License-Identifier: GPL-3.0-or-later
"""Formatting tests."""

from __future__ import annotations

import pytest

from rexx_lsp.formatting import format_text


def test_format_do_end_block_in_routine():
    source = (
        "::routine foo\n"
        "say 'x'\n"
        "do i = 1 to 2\n"
        "say i\n"
        "end\n"
    )
    expected = (
        "::Routine foo\n"
        "  Say 'x'\n"
        "  Do i = 1 To 2\n"
        "    Say i\n"
        "  End\n"
    )
    assert format_text(source) == expected


def test_format_resets_body_indent_on_next_directive():
    source = (
        "::routine foo\n"
        "say 1\n"
        "::routine bar\n"
        "say 2\n"
    )
    expected = (
        "::Routine foo\n"
        "  Say 1\n"
        "::Routine bar\n"
        "  Say 2\n"
    )
    assert format_text(source) == expected


def test_format_if_then_do_indentation():
    source = (
        "::routine demo\n"
        "if a = 1 then do\n"
        "say a\n"
        "end\n"
    )
    expected = (
        "::Routine demo\n"
        "  If a = 1 Then Do\n"
        "    Say a\n"
        "  End\n"
    )
    assert format_text(source) == expected


def test_format_capitalizes_grammar_keywords_and_directives():
    source = (
        "::method run\n"
        "say 'x'\n"
        "call helper\n"
        "return 0\n"
    )
    expected = (
        "::Method run\n"
        "  Say 'x'\n"
        "  Call helper\n"
        "  Return 0\n"
    )
    assert format_text(source) == expected


@pytest.mark.parametrize(
    ("keyword_case", "expected"),
    [
        (
            "uppercase",
            (
                "::ROUTINE MyRoutine\n"
                "  SAY MyVar 'SaY DO' /* SaY DO */\n"
                "  DO i = 1 TO 2\n"
                "  END\n"
            ),
        ),
        (
            "lowercase",
            (
                "::routine MyRoutine\n"
                "  say MyVar 'SaY DO' /* SaY DO */\n"
                "  do i = 1 to 2\n"
                "  end\n"
            ),
        ),
        (
            "capitalized",
            (
                "::Routine MyRoutine\n"
                "  Say MyVar 'SaY DO' /* SaY DO */\n"
                "  Do i = 1 To 2\n"
                "  End\n"
            ),
        ),
    ],
)
def test_format_keyword_case_preserves_non_keywords(keyword_case, expected):
    source = (
        "::routine MyRoutine\n"
        "Say MyVar 'SaY DO' /* SaY DO */\n"
        "Do i = 1 To 2\n"
        "End\n"
    )

    assert format_text(source, keyword_case=keyword_case) == expected


def test_format_is_idempotent():
    source = (
        "::routine foo\n"
        "say 'x'\n"
        "if a = 1 then do\n"
        "say a\n"
        "end\n"
        "::method bar\n"
        "return 0\n"
    )

    formatted = format_text(source)

    assert format_text(formatted) == formatted
