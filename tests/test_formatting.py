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
        "::ROUTINE foo\n"
        "  SAY 'x'\n"
        "  DO i = 1 TO 2\n"
        "    SAY i\n"
        "  END\n"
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
        "::ROUTINE foo\n"
        "  SAY 1\n"
        "::ROUTINE bar\n"
        "  SAY 2\n"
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
        "::ROUTINE demo\n"
        "  IF a = 1 THEN DO\n"
        "    SAY a\n"
        "  END\n"
    )
    assert format_text(source) == expected


def test_format_uppercases_grammar_keywords_and_directives():
    source = (
        "::method run\n"
        "say 'x'\n"
        "call helper\n"
        "return 0\n"
    )
    expected = (
        "::METHOD run\n"
        "  SAY 'x'\n"
        "  CALL helper\n"
        "  RETURN 0\n"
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
            "preserve",
            (
                "::routine MyRoutine\n"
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
