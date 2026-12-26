# SPDX-License-Identifier: GPL-3.0-or-later
"""
formatting.py — lightweight Rexx/ooRexx source formatter.

The formatter is intentionally conservative: it normalizes indentation
for common structural constructs (DO/END/SELECT/LOOP and ooRexx
method/routine directive bodies) while preserving source text
otherwise.
"""

from __future__ import annotations

import re

_WORD_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_DIRECTIVE_RE = re.compile(r"::[A-Za-z_][A-Za-z0-9_]*")
_THEN_DO_RE = re.compile(r"\bTHEN\s+DO\b", re.IGNORECASE)

_DEDENTERS = {"END", "ELSE", "WHEN", "OTHERWISE"}
_OPENERS = {"DO", "SELECT", "LOOP"}
_DIRECTIVE_BODY_START = {"::METHOD", "::ROUTINE"}
_STYLE_LEADERS = {
    "IF", "THEN", "ELSE", "WHEN", "OTHERWISE", "DO", "END", "SELECT",
    "LOOP", "CALL", "SAY", "RETURN", "EXIT", "SIGNAL", "PARSE", "USE",
}


def format_text(
    text: str,
    tab_size: int = 2,
    insert_spaces: bool = True,
) -> str:
    """Return formatted text for a Rexx/ooRexx document."""
    if tab_size <= 0:
        tab_size = 2
    indent_unit = (" " * tab_size) if insert_spaces else "\t"

    block_depth = 0
    in_directive_body = False
    out: list[str] = []

    for line in text.splitlines(keepends=True):
        body = line[:-1] if line.endswith("\n") else line
        newline = "\n" if line.endswith("\n") else ""
        stripped = body.lstrip()

        if stripped == "":
            out.append(newline)
            continue

        token = _leading_token(stripped)
        is_directive = token.startswith("::") if token else False

        if is_directive:
            in_directive_body = False

        stripped = _normalize_leading_token(stripped, token)

        effective_depth = block_depth
        if token in _DEDENTERS:
            effective_depth = max(0, effective_depth - 1)

        level = effective_depth + (1 if in_directive_body else 0)
        out.append(f"{indent_unit * level}{stripped.rstrip()}{newline}")

        if token in _DEDENTERS:
            block_depth = max(0, block_depth - 1)
        if token in _OPENERS:
            block_depth += 1
        if token == "IF" and _THEN_DO_RE.search(stripped):
            block_depth += 1
        if token in {"ELSE", "WHEN", "OTHERWISE"} and _contains_do(stripped):
            block_depth += 1

        if is_directive:
            in_directive_body = token in _DIRECTIVE_BODY_START

    return "".join(out)


def _leading_token(line: str) -> str:
    directive = _DIRECTIVE_RE.match(line)
    if directive:
        return directive.group(0).upper()
    word = _WORD_RE.match(line)
    return word.group(0).upper() if word else ""


def _contains_do(line: str) -> bool:
    parts = line.upper().split()
    return "DO" in parts[1:] if parts else False


def _normalize_leading_token(line: str, token: str) -> str:
    if not token:
        return line
    if token.startswith("::"):
        return _DIRECTIVE_RE.sub(token, line, count=1)
    if token in _STYLE_LEADERS:
        return _WORD_RE.sub(token, line, count=1)
    return line
