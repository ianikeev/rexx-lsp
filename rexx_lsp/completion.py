# SPDX-License-Identifier: GPL-3.0-or-later
"""
completion.py — context-sensitive ooRexx-first completion support.
"""

from __future__ import annotations

import re

from lsprotocol import types
from tree_sitter import Tree

DIRECTIVES = [
    "::CLASS", "::METHOD", "::ROUTINE", "::ATTRIBUTE", "::CONSTANT",
    "::OPTIONS", "::REQUIRES", "::ANNOTATE", "::RESOURCE",
]

# Keep these lists aligned with the directive productions in tree-sitter-rexx.
DIRECTIVE_OPTIONS: dict[str, list[str]] = {
    "::CLASS": [
        "ABSTRACT", "METACLASS", "PRIVATE", "PUBLIC", "MIXINCLASS",
        "SUBCLASS", "INHERIT",
    ],
    "::METHOD": [
        "ABSTRACT", "ATTRIBUTE", "CLASS", "GUARDED", "PACKAGE",
        "PRIVATE", "PROTECTED", "PUBLIC", "UNGUARDED", "UNPROTECTED",
        "DELEGATE", "EXTERNAL",
    ],
    "::ROUTINE": ["PRIVATE", "PUBLIC", "EXTERNAL"],
    "::ATTRIBUTE": [
        "ABSTRACT", "CLASS", "GET", "GUARDED", "PACKAGE", "PRIVATE",
        "PROTECTED", "PUBLIC", "SET", "UNGUARDED", "UNPROTECTED",
        "DELEGATE", "EXTERNAL",
    ],
    "::OPTIONS": [
        "DIGITS", "FUZZ", "FORM", "TRACE", "ALL", "ERROR", "FAILURE",
        "LOSTDIGITS", "NOSTRING", "NOTREADY", "NOVALUE", "CONDITION",
        "SYNTAX", "SOURCE", "NOSOURCE", "PROLOG", "NOPROLOG",
    ],
    "::REQUIRES": ["LIBRARY", "NAMESPACE"],
    "::ANNOTATE": ["ATTRIBUTE", "CLASS", "CONSTANT", "METHOD", "PACKAGE", "ROUTINE"],
    "::RESOURCE": ["END"],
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

_DIRECTIVE_RE = re.compile(r"(::[A-Za-z]+)")
_WORD_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_EXPRESSION_LEADERS = {
    "SAY", "RETURN", "REPLY", "EXIT", "PUSH", "QUEUE", "IF", "WHEN",
    "UNTIL", "WHILE", "TO", "BY", "FOR", "OVER",
}


def completions_for(
    text: str,
    point: tuple[int, int],
    *,
    tree: Tree | None = None,
) -> list[types.CompletionItem]:
    """Return completion items appropriate to the cursor's current context.

    ``tree`` is optional to preserve the original public API. The current
    context classifier uses the grammar tree as supporting evidence while
    retaining a line-based fallback for incomplete editor input.
    """
    row, col = point
    lines = text.split("\n")
    if row < 0 or row >= len(lines):
        return []

    line = lines[row]
    col = max(0, min(col, len(line)))
    prefix = _prefix(line, col)
    context, directive = completion_context(tree, text, point)

    if context == "directive":
        items = _items(DIRECTIVES, types.CompletionItemKind.Keyword)
    elif context == "directive_option":
        items = _items(
            DIRECTIVE_OPTIONS.get(directive, []),
            types.CompletionItemKind.EnumMember,
        )
    elif context == "expression":
        items = _items(BUILTINS, types.CompletionItemKind.Function)
    elif context in {"directive_name", "routine_reference", "label_reference", "method_selector"}:
        items = []
    else:
        # Preserve the useful broad fallback for a bare/unknown prefix.
        items = _items(KEYWORDS, types.CompletionItemKind.Keyword)
        items.extend(_items(BUILTINS, types.CompletionItemKind.Function))

    return _filter_and_rank(items, prefix)


def completion_context(
    tree: Tree | None,
    text: str,
    point: tuple[int, int],
) -> tuple[str, str]:
    """Classify a cursor position; return ``(context, directive_name)``.

    Tree-sitter is deliberately advisory here: completion must continue to
    work while the user is typing syntactically incomplete source.
    """
    row, col = point
    lines = text.split("\n")
    if row < 0 or row >= len(lines):
        return "unknown", ""
    line = lines[row]
    col = max(0, min(col, len(line)))
    before = line[:col]
    stripped = before.lstrip()

    directive_match = _DIRECTIVE_RE.match(stripped)
    if stripped.startswith("::"):
        if directive_match is None:
            return "directive", ""
        directive = directive_match.group(1).upper()
        if directive not in DIRECTIVES:
            return "directive", ""
        tail = stripped[directive_match.end():]
        # The directive's required name must be present before options are
        # offered. A partially typed second token is still the name itself.
        completed = tail.split()
        if tail and not tail[-1].isspace() and completed:
            completed = completed[:-1]
        if directive in {"::OPTIONS", "::ANNOTATE"} and not completed:
            return "directive_option", directive
        if directive == "::ANNOTATE" and completed and completed[0].upper() in {
            "ATTRIBUTE", "CLASS", "CONSTANT", "METHOD", "ROUTINE"
        } and len(completed) == 1:
            return "directive_name", directive
        if not completed:
            return "directive_name", directive
        return "directive_option", directive

    if re.search(r"~\s*[A-Za-z0-9_]*$", before):
        return "method_selector", ""
    if re.search(r"\bCALL\s+[A-Za-z0-9_]*$", before, re.IGNORECASE):
        return "routine_reference", ""
    if re.search(r"\bSIGNAL\s+[A-Za-z0-9_]*$", before, re.IGNORECASE):
        return "label_reference", ""

    # Prefer syntax-tree evidence for expression contexts. The line checks
    # below cover whitespace and ERROR nodes at the active cursor position.
    ancestors = _ancestor_types(tree, text, point)
    if ancestors.intersection({"expr", "postfix_expr", "paren_or_args", "call_args"}):
        return "expression", ""

    first = _WORD_RE.match(stripped)
    first_word = first.group(0).upper() if first else ""
    remainder = stripped[first.end():] if first else ""
    if first_word in _EXPRESSION_LEADERS and remainder.strip():
        return "expression", ""
    if re.search(r"(?:\+=|-=|\*=|/=|//=|\*\*=|&&=|\|\|=|%=|=)\s*[^=]*$", before):
        return "expression", ""
    if first_word in {"SAY", "RETURN", "REPLY", "EXIT", "PUSH", "QUEUE"}:
        return "expression", ""

    return "general", ""


def _ancestor_types(
    tree: Tree | None,
    text: str,
    point: tuple[int, int],
) -> set[str]:
    if tree is None:
        return set()
    row, col = point
    lines = text.split("\n")
    if row < 0 or row >= len(lines):
        return set()
    byte_col = len(lines[row][:max(0, min(col, len(lines[row])))].encode("utf-8"))
    try:
        node = tree.root_node.descendant_for_point_range(
            (row, byte_col), (row, byte_col)
        )
    except (AttributeError, ValueError):
        return set()
    result: set[str] = set()
    while node is not None:
        result.add(node.type)
        node = node.parent
    return result


def _items(values: list[str], kind: types.CompletionItemKind) -> list[types.CompletionItem]:
    return [
        types.CompletionItem(label=value, kind=kind, insert_text=value)
        for value in values
    ]


def _filter_and_rank(
    items: list[types.CompletionItem],
    prefix: str,
) -> list[types.CompletionItem]:
    if not prefix:
        return items
    up = prefix.upper()
    return [item for item in items if item.label.upper().startswith(up)]


def _prefix(line: str, col: int) -> str:
    allowed = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_:")
    i = col
    while i > 0 and line[i - 1] in allowed:
        i -= 1
    return line[i:col]
