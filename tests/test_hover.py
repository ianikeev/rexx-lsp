# SPDX-License-Identifier: GPL-3.0-or-later
"""Hover docs tests."""

from __future__ import annotations

from rexx_lsp.hover import hover_for_word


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
