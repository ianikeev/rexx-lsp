# SPDX-License-Identifier: GPL-3.0-or-later
"""
hover.py — hover docs for Rexx/ooRexx symbols.
"""

from __future__ import annotations

from lsprotocol import types

_DOCS: dict[str, str] = {
    "::CLASS": "Declare an ooRexx class package element.",
    "::METHOD": "Declare a class method (instance/class behavior entry).",
    "::ROUTINE": "Declare a package-level routine.",
    "::ATTRIBUTE": "Declare an ooRexx attribute (property).",
    "::CONSTANT": "Declare a package/class constant.",
    "::OPTIONS": "Set package options for ooRexx source processing.",
    "::REQUIRES": "Load another ooRexx package dependency.",
    "::ANNOTATE": "Attach metadata annotations.",
    "::RESOURCE": "Define a raw resource body block.",
    "IF": "Conditional branch. Often paired with THEN/ELSE.",
    "THEN": "IF/WHEN continuation keyword.",
    "ELSE": "Alternative branch for IF.",
    "DO": "Start a block or loop construct.",
    "END": "Close DO/SELECT/LOOP and related blocks.",
    "SELECT": "Multi-branch conditional block (WHEN/OTHERWISE).",
    "WHEN": "Branch clause inside SELECT.",
    "OTHERWISE": "Default branch inside SELECT.",
    "LOOP": "ooRexx loop form (DO synonym with loop options).",
    "USE": "Bind method/routine arguments or locals (e.g. USE ARG).",
    "EXPOSE": "Expose caller variables into procedure scope.",
    "GUARD": "ooRexx concurrency guard control.",
    "RAISE": "Signal condition/error with ooRexx condition control.",
    "FORWARD": "Forward current message handling.",
    "CALL": "Invoke routine/label/subcommand.",
    "SAY": "Write output line to standard output.",
    "PARSE": "Tokenize input text into variables by template.",
    "RETURN": "Return from routine/method with optional value.",
    "REPLY": "Reply in ooRexx message processing context.",
    "SUBSTR": "Built-in substring function.",
    "TRANSLATE": "Built-in text translation function.",
    "WORDS": "Built-in word-count function.",
    "WORDPOS": "Built-in word-position search function.",
    "LENGTH": "Built-in string length function.",
}


def hover_for_word(word: str) -> types.Hover | None:
    if not word:
        return None
    up = word.upper()
    text = _DOCS.get(up)
    if text is None and not up.startswith("::"):
        text = _DOCS.get(f"::{up}")
        if text is not None:
            up = f"::{up}"
    if text is None:
        return None
    return types.Hover(
        contents=types.MarkupContent(
            kind=types.MarkupKind.Markdown,
            value=f"**{up}**\n\n{text}",
        )
    )
