# SPDX-License-Identifier: GPL-3.0-or-later
"""Hover docs tests."""

from __future__ import annotations

from rexx_lsp.hover import hover_for_symbol, hover_for_word
from rexx_lsp.semantic import SourceRange, Symbol


def test_hover_for_directive():
    h = hover_for_word("routine")
    assert h is not None
    assert "::ROUTINE" in h.contents.value


def test_hover_for_keyword():
    h = hover_for_word("say")
    assert h is not None
    assert "**SAY**" in h.contents.value


def test_hover_unknown_returns_none():
    assert hover_for_word("not-a-known-rexx-token") is None


def test_hover_for_document_symbol_includes_kind_and_declaration():
    source = "::routine helper public\n  return 1\n"
    symbol = Symbol(
        id="symbol:routine:0",
        name="helper",
        kind="routine",
        declaration=SourceRange(
            start_byte=10,
            end_byte=16,
            start_point=(0, 10),
            end_point=(0, 16),
        ),
        scope_id="scope:document",
    )

    hover = hover_for_symbol(symbol, source)

    assert "**Routine** `helper`" in hover.contents.value
    assert "::routine helper public" in hover.contents.value
    assert "```rexx" in hover.contents.value
