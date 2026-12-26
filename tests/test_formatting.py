# SPDX-License-Identifier: GPL-3.0-or-later
"""Formatting tests."""

from __future__ import annotations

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
        "::routine foo\n"
        "  say 'x'\n"
        "  do i = 1 to 2\n"
        "    say i\n"
        "  end\n"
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
        "::routine foo\n"
        "  say 1\n"
        "::routine bar\n"
        "  say 2\n"
    )
    assert format_text(source) == expected
