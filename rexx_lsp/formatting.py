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

from tree_sitter import Parser, Tree

from .grammar import load_language

_WORD_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_DIRECTIVE_RE = re.compile(r"::[A-Za-z_][A-Za-z0-9_]*")
_THEN_DO_RE = re.compile(r"\bTHEN\s+DO\b", re.IGNORECASE)

_DEDENTERS = {"END", "ELSE", "WHEN", "OTHERWISE"}
_OPENERS = {"DO", "SELECT", "LOOP"}
_DIRECTIVE_BODY_START = {"::METHOD", "::ROUTINE"}

_KEYWORD_NODE_RE = re.compile(r"^(?:::)?[A-Z][A-Z0-9_]*$")


def _apply_keyword_case(
    text: str,
    tree: Tree,
    keyword_case: str,
) -> str:
    source = text.encode("utf-8")
    replacements: list[tuple[int, int, bytes]] = []
    stack = [tree.root_node]

    while stack:
        node = stack.pop()

        if (
            not node.is_named
            and _KEYWORD_NODE_RE.fullmatch(node.type)
        ):
            original = source[node.start_byte:node.end_byte]

            if keyword_case == "uppercase":
                replacement = original.upper()
            elif keyword_case == "lowercase":
                replacement = original.lower()
            else:
                prefix_length = 2 if original.startswith(b"::") else 0
                replacement = (
                    original[:prefix_length]
                    + original[prefix_length:prefix_length + 1].upper()
                    + original[prefix_length + 1:].lower()
                )
            if replacement != original:
                replacements.append(
                    (node.start_byte, node.end_byte, replacement)
                )

        stack.extend(node.children)

    for start, end, replacement in sorted(
        replacements, reverse=True
    ):
        source = source[:start] + replacement + source[end:]

    return source.decode("utf-8")


def format_text(
    text: str,
    tab_size: int = 2,
    insert_spaces: bool = True,
    keyword_case: str = "capitalized",
    tree: Tree | None = None,
) -> str:
    """Return formatted text for a Rexx/ooRexx document."""
    if keyword_case not in {
        "uppercase", "lowercase", "capitalized"
    }:
        raise ValueError(f"unsupported keyword case: {keyword_case}")

    if tree is None:
        parser = Parser(load_language())
        tree = parser.parse(text.encode("utf-8"))

    text = _apply_keyword_case(text, tree, keyword_case)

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
