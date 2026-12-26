# SPDX-License-Identifier: GPL-3.0-or-later
"""
completion.py — ooRexx-first completion support.
"""

from __future__ import annotations

from lsprotocol import types

DIRECTIVES = [
    "::CLASS", "::METHOD", "::ROUTINE", "::ATTRIBUTE", "::CONSTANT",
    "::OPTIONS", "::REQUIRES", "::ANNOTATE", "::RESOURCE",
]

DIRECTIVE_OPTIONS: dict[str, list[str]] = {
    "::CLASS": [
        "PUBLIC", "PRIVATE", "ABSTRACT", "METACLASS", "MIXINCLASS",
        "SUBCLASS", "INHERIT",
    ],
    "::METHOD": [
        "PUBLIC", "PRIVATE", "PROTECTED", "UNPROTECTED", "GUARDED",
        "UNGUARDED", "EXTERNAL",
    ],
    "::ROUTINE": ["PUBLIC", "PRIVATE"],
    "::ATTRIBUTE": ["GET", "SET", "PUBLIC", "PRIVATE", "PROTECTED"],
}

KEYWORDS = [
    "IF", "THEN", "ELSE", "DO", "END", "SELECT", "WHEN", "OTHERWISE",
    "LOOP", "USE", "ARG", "EXPOSE", "RAISE", "FORWARD", "GUARD",
    "RETURN", "REPLY", "CALL", "SAY", "SIGNAL", "PARSE", "PROCEDURE",
    "NUMERIC", "TRACE", "ADDRESS", "CLASS", "METHOD", "ROUTINE",
    "ATTRIBUTE", "CONSTANT",
]

BUILTINS = [
    "ABBREV", "ABS", "B2X", "BITAND", "BITOR", "BITXOR", "COPIES",
    "DATATYPE", "D2C", "D2X", "FORMAT", "LEFT", "LENGTH", "LINEIN",
    "LINEOUT", "POS", "RIGHT", "SPACE", "STREAM", "STRIP", "SUBSTR",
    "TIME", "TRANSLATE", "VALUE", "WORD", "WORDPOS", "WORDS",
]


def completions_for(text: str, point: tuple[int, int]) -> list[types.CompletionItem]:
    row, col = point
    lines = text.split("\n")
    if row < 0 or row >= len(lines):
        return []
    line = lines[row]
    col = max(0, min(col, len(line)))
    prefix = _prefix(line, col)
    stripped = line.lstrip().upper()
    directive = _leading_directive(stripped)

    items: list[types.CompletionItem] = []
    if prefix.startswith("::") or (directive and stripped.startswith("::")):
        items.extend(_items(DIRECTIVES, types.CompletionItemKind.Keyword))
        if directive in DIRECTIVE_OPTIONS:
            items.extend(
                _items(DIRECTIVE_OPTIONS[directive], types.CompletionItemKind.EnumMember)
            )
    else:
        items.extend(_items(KEYWORDS, types.CompletionItemKind.Keyword))
        items.extend(_items(BUILTINS, types.CompletionItemKind.Function))

    return _filter_and_rank(items, prefix)


def _items(values: list[str], kind: types.CompletionItemKind) -> list[types.CompletionItem]:
    return [
        types.CompletionItem(
            label=value,
            kind=kind,
            insert_text=value,
        )
        for value in values
    ]


def _filter_and_rank(
    items: list[types.CompletionItem],
    prefix: str,
) -> list[types.CompletionItem]:
    if not prefix:
        return items
    up = prefix.upper()
    out: list[types.CompletionItem] = []
    for item in items:
        if item.label.upper().startswith(up):
            out.append(item)
    return out


def _prefix(line: str, col: int) -> str:
    allowed = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_:")
    i = col
    while i > 0 and line[i - 1] in allowed:
        i -= 1
    return line[i:col]


def _leading_directive(stripped_upper_line: str) -> str:
    for directive in DIRECTIVES:
        if stripped_upper_line.startswith(directive):
            return directive
    return ""
