# SPDX-License-Identifier: GPL-3.0-or-later
"""
analysis.py — pure functions over a parsed Rexx/ooRexx document.

Everything here takes a tree-sitter tree plus the source text and
returns plain data (or lsprotocol values); nothing in this module
talks to the editor.  That keeps the logic unit-testable without an
LSP round trip.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from lsprotocol import types
from tree_sitter import Node, Tree

from .semantic import (
        Symbol,
        build_semantic_model,
        collect_references,
        infer_variable_classes,
        _top_level_node,
)

# node type -> (SymbolKind, human label)
SYMBOL_KINDS: dict[str, tuple[types.SymbolKind, str]] = {
    "class_directive": (types.SymbolKind.Class, "class"),
    "method_directive": (types.SymbolKind.Method, "method"),
    "routine_directive": (types.SymbolKind.Function, "routine"),
    "attribute_directive": (types.SymbolKind.Property, "attribute"),
    "constant_directive": (types.SymbolKind.Constant, "constant"),
    "label": (types.SymbolKind.Key, "label"),
}

# Directives whose definitions may be navigated to.
DEFINABLE: tuple[str, ...] = (
    "class_directive",
    "method_directive",
    "routine_directive",
    "attribute_directive",
    "constant_directive",
    "label",
)

MAX_SNIPPET = 24


_MISSING_TOKEN_LABELS = {
    "END": "END",
    "THEN": "THEN",
    "DO": "DO",
    "TO": "TO",
    "BY": "BY",
    "FOR": "FOR",
    "WHILE": "WHILE",
    "UNTIL": "UNTIL",
    "OTHERWISE": "OTHERWISE",
    "RPAREN": ")",
    "LPAREN": "(",
    "RBRACKET": "]",
    "LBRACKET": "[",
    "RBRACE": "}",
    "LBRACE": "{",
    ")": ")",
    "(": "(",
    "]": "]",
    "[": "[",
    "}": "}",
    "{": "{",
    ",": ",",
    ";": ";",
}


# ---------------------------------------------------------------- points


def _byte_col_to_utf16(line: str, byte_col: int) -> int:
    """Convert a tree-sitter byte column into an LSP utf-16 character."""
    raw = line.encode("utf-8")[:byte_col]
    chars = raw.decode("utf-8", errors="replace")
    return len(chars.encode("utf-16-le")) // 2


def _char_col_to_utf16(line: str, char_col: int) -> int:
    chars = line[:char_col]
    return len(chars.encode("utf-16-le")) // 2


@dataclass(frozen=True)
class _Lines:
    """Line table for point -> Position conversion."""

    text: str
    lines: list[str] = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "lines", self.text.split("\n"))

    def position(self, point: tuple[int, int]) -> types.Position:
        row, col = point
        row = max(0, min(row, len(self.lines) - 1))
        line = self.lines[row] if self.lines else ""
        return types.Position(
            line=row, character=_byte_col_to_utf16(line, col)
        )

    def range(
        self, start: tuple[int, int], end: tuple[int, int]
    ) -> types.Range:
        return types.Range(
            start=self.position(start), end=self.position(end)
        )

    def line_range(self, line: int) -> types.Range:
        """Full-width range for a 1-based interpreter line number."""
        row = max(0, min(line - 1, len(self.lines) - 1))
        return types.Range(
            start=types.Position(line=row, character=0),
            end=types.Position(
                line=row,
                character=(
                    _char_col_to_utf16(self.lines[row], len(self.lines[row]))
                    if self.lines else 0
                ),
            ),
        )


# ------------------------------------------------------------ diagnostics


def collect_diagnostics(
    tree: Tree, text: str, *, include_warnings: bool = True
) -> list[types.Diagnostic]:
    """Return syntax diagnostics and, optionally, structural warnings."""
    lines = _Lines(text)
    diags: list[types.Diagnostic] = []

    def visit(node: Node, *, inside_error: bool = False) -> None:
        for child in node.children:
            is_error = child.type == "ERROR"

            if is_error and not inside_error:
                snippet = _snippet(child, text)
                message = "Unexpected syntax" + (
                    f" near {snippet}" if snippet else ""
                )
                diags.append(types.Diagnostic(
                    range=lines.range(
                        (child.start_point.row, child.start_point.column),
                        (child.end_point.row, child.end_point.column),
                    ),
                    message=message,
                    severity=types.DiagnosticSeverity.Error,
                    source="rexx-lsp",
                    code="syntax-error",
                ))
            elif child.is_missing:
                diags.append(types.Diagnostic(
                    range=lines.range(
                        (child.start_point.row, child.start_point.column),
                        (child.end_point.row, child.end_point.column),
                    ),
                    message=_missing_token_message(child.type),
                    severity=types.DiagnosticSeverity.Error,
                    source="rexx-lsp",
                    code="missing-token",
                ))

            visit(child, inside_error=inside_error or is_error)

    visit(tree.root_node)
    if include_warnings:
        diags.extend(_collect_structure_warnings(tree, text))
    diags.sort(key=lambda d: (d.range.start.line, d.range.start.character))
    return diags


def _missing_token_message(token_type: str) -> str:
    """Describe a Tree-sitter MISSING node without exposing grammar internals."""
    if token_type == "identifier":
        return "Expected an identifier."

    label = _MISSING_TOKEN_LABELS.get(token_type)
    if label is not None:
        if label in ("(", ")", "[", "]", "{", "}", ",", ";"):
            return f"Expected '{label}'."
        return f"Expected {label}."

    # Uppercase symbols are generally named language tokens. Keep this
    # fallback readable while avoiding internal lower-case rule names.
    if token_type.isupper() and token_type.replace("_", "").isalnum():
        return f"Expected {token_type.replace('_', ' ')}."

    return "Expected a required token."


def _snippet(node: Node, text: str) -> str:
    raw = _node_text(node, text).strip()
    raw = raw[:MAX_SNIPPET] + ("..." if len(raw) > MAX_SNIPPET else "")
    return f"'{raw}'" if raw else ""


# ---------------------------------------------------------------- symbols


def _node_text(node: Node, text: str) -> str:
    """Return a syntax node's text using its UTF-8 byte range."""
    return text.encode("utf-8")[node.start_byte:node.end_byte].decode("utf-8")


def _directive_name(node: Node, text: str) -> str | None:
    """The value of the `name` field of a directive, quotes stripped."""
    name_node = node.child_by_field_name("name")
    if name_node is None:
        return None
    raw = _node_text(name_node, text)
    if name_node.type == "string" and len(raw) >= 2 and raw[0] == raw[-1] \
            and raw[0] in "'\"":
        raw = raw[1:-1]
    return raw or None


def document_symbols(tree: Tree, text: str) -> list[types.DocumentSymbol]:
    """Build a document-symbol outline.

    ooRexx directive bodies are flat in the parse tree (the clauses of
    a ::METHOD are siblings of the directive), so nesting is
    reconstructed by order: every ::METHOD/::ATTRIBUTE/::CONSTANT
    after a ::CLASS belongs to it, labels belong to the innermost
    open method/routine.
    """
    lines = _Lines(text)
    top: list[types.DocumentSymbol] = []
    current_class: _SymBox | None = None
    current_body: _SymBox | None = None

    for node in tree.root_node.named_children:
        info = SYMBOL_KINDS.get(node.type)
        if info is None:
            continue
        kind, label = info
        name = _directive_name(node, text)
        if not name:
            continue
        name_node = node.child_by_field_name("name")
        sym = types.DocumentSymbol(
            name=name,
            detail=label,
            kind=kind,
            range=lines.range(
                (node.start_point.row, node.start_point.column),
                (node.end_point.row, node.end_point.column),
            ),
            selection_range=lines.range(
                (name_node.start_point.row, name_node.start_point.column),
                (name_node.end_point.row, name_node.end_point.column),
            ),
            children=[],
        )

        if node.type == "class_directive":
            top.append(sym)
            current_class = _SymBox(sym)
            current_body = None
        elif node.type in ("method_directive",):
            # ooRexx: a ::METHOD after ::CLASS belongs to the class
            _add(top, current_class, sym)
            current_body = _SymBox(sym)
        elif node.type == "routine_directive":
            # ::ROUTINE is a file-level routine, never a class member
            top.append(sym)
            current_body = _SymBox(sym)
        elif node.type == "label":
            if current_body is not None:
                current_body.sym.children.append(sym)
            elif current_class is not None:
                current_class.sym.children.append(sym)
            else:
                top.append(sym)
        else:  # attribute, constant
            _add(top, current_class, sym)

    return top


class _SymBox:
    __slots__ = ("sym",)

    def __init__(self, sym: types.DocumentSymbol) -> None:
        self.sym = sym


def _add(
    top: list[types.DocumentSymbol],
    current_class: _SymBox | None,
    sym: types.DocumentSymbol,
) -> None:
    if current_class is not None:
        current_class.sym.children.append(sym)
    else:
        top.append(sym)


# ------------------------------------------------------------- definitions

@dataclass(frozen=True)
class Definition:
    """A navigable definition site."""

    symbol: Symbol
    owner_class: str | None = None


_KIND_NODE_TYPES = {
    "class": "class_directive",
    "method": "method_directive",
    "routine": "routine_directive",
    "attribute": "attribute_directive",
    "constant": "constant_directive",
    "label": "label",
}


def collect_definitions(tree: Tree, text: str) -> dict[str, list[Definition]]:
    """Map lowercase name -> semantic definition sites."""
    model = build_semantic_model(tree, text)

    scopes = {scope.id: scope for scope in model.scopes}
    symbols = {symbol.id: symbol for symbol in model.symbols}

    table: dict[str, list[Definition]] = {}

    for symbol in model.symbols:
        owner_class = None

        if symbol.kind in {"method", "attribute", "constant"}:
            scope = scopes[symbol.scope_id]

            if scope.kind == "class" and scope.owner_symbol_id is not None:
                owner = symbols[scope.owner_symbol_id]
                owner_class = owner.name

        table.setdefault(symbol.name.lower(), []).append(
            Definition(
                symbol=symbol,
                owner_class=owner_class,
            )
        )

    return table


def _definition_locations(
    tree: Tree,
    text: str,
    name: str,
    uri: str,
    owner_class: str | None = None,
    kinds: set[str] | tuple[str, ...] | None = None,
) -> list[types.Location]:
    """Find definition locations, optionally restricted to node types."""
    if not name:
        return []

    lines = _Lines(text)
    found: list[types.Location] = []

    for definition in collect_definitions(tree, text).get(name.lower(), []):
        symbol = definition.symbol

        if kinds is not None:
            node_type = _KIND_NODE_TYPES[symbol.kind]
            if node_type not in kinds:
                continue

        if owner_class is not None:
            if (definition.owner_class or "").lower() != owner_class.lower():
                continue

        source_range = symbol.declaration

        found.append(types.Location(
            uri=uri,
            range=lines.range(
                source_range.start_point,
                source_range.end_point,
            ),
        ))

    return found


def symbol_at(
    tree: Tree,
    text: str,
    point: tuple[int, int],
) -> Symbol | None:
    """Resolve the semantic symbol at a source position."""
    row, col = point
    lines = text.split("\n")

    if row < 0 or row >= len(lines):
        return None

    line = lines[row]
    if col < 0 or col >= len(line):
        return None

    byte_col = len(line[:col].encode("utf-8"))
    byte_end = byte_col + len(line[col].encode("utf-8"))

    byte_offset = (
        len("\n".join(lines[:row]).encode("utf-8"))
        + (1 if row else 0)
        + byte_col
    )

    model = build_semantic_model(tree, text)
    symbols_by_id = {symbol.id: symbol for symbol in model.symbols}

    # Declaration sites are represented by their symbol's declaration range.
    for symbol in model.symbols:
        source_range = symbol.declaration
        if source_range.start_byte <= byte_offset < source_range.end_byte:
            return symbol

    # References are resolved by symbol identity, not spelling.
    references = collect_references(tree, text)

    # Find the syntax node under the cursor. This also handles class
    # references such as .BuildConfig, whose semantic range excludes ".".
    node = tree.root_node.descendant_for_point_range(
        (row, byte_col),
        (row, byte_end),
    )

    while node is not None and node.type not in {"identifier", "string"}:
        node = node.parent

    if node is None:
        return None

    for reference in references:
        if reference.symbol_id is None:
            continue

        source_range = reference.range
        if (
            node.start_byte <= source_range.start_byte
            and source_range.end_byte <= node.end_byte
            and node.start_byte <= byte_offset < node.end_byte
        ):
            return symbols_by_id.get(reference.symbol_id)

    return None



# ------------------------------------------------------ semantic tokens

SEMANTIC_TOKEN_TYPES = [
    "class", "method", "function", "property", "enumMember",
    "variable", "keyword", "string", "number", "comment", "operator",
]
SEMANTIC_TOKEN_MODIFIERS = ["declaration", "readonly"]


def semantic_tokens(tree: Tree, text: str) -> list[int]:
    """Return full-document semantic tokens in LSP's delta-encoded form.

    Syntax categories come from Tree-sitter leaves; document-local symbol
    identity refines declarations and resolved references. Unknown identifiers
    remain variables rather than being assigned speculative types.
    """
    source = text.encode("utf-8")
    lines = _Lines(text)
    model = build_semantic_model(tree, text)
    symbols = {symbol.id: symbol for symbol in model.symbols}

    declarations = {
        (symbol.declaration.start_byte, symbol.declaration.end_byte): symbol
        for symbol in model.symbols
    }
    references = {
        (reference.range.start_byte, reference.range.end_byte): reference
        for reference in collect_references(tree, text)
        if reference.symbol_id is not None
    }

    from .completion import BUILTINS

    builtin_names = {name.upper() for name in BUILTINS}
    token_index = {name: index for index, name in enumerate(SEMANTIC_TOKEN_TYPES)}
    modifier_index = {
        name: index for index, name in enumerate(SEMANTIC_TOKEN_MODIFIERS)
    }
    absolute: list[tuple[int, int, int, int, int]] = []

    symbol_types = {
        "class": "class",
        "method": "method",
        "routine": "function",
        "attribute": "property",
        "constant": "property",
        "label": "enumMember",
    }

    def add(node, category: str, modifiers: int = 0) -> None:
        start = node.start_byte
        end = node.end_byte
        if end <= start:
            return
        start_row, start_col = node.start_point
        end_row, end_col = node.end_point
        start_position = lines.position((start_row, start_col))
        end_position = lines.position((end_row, end_col))
        if start_position.line != end_position.line:
            # LSP semantic tokens are single-line. Multiline comments/strings
            # are split at line boundaries below.
            raw = source[start:end].decode("utf-8")
            pieces = raw.split("\n")
            byte_offset = start
            for offset, piece in enumerate(pieces):
                if piece:
                    row = start_row + offset
                    col = start_col if offset == 0 else 0
                    length = len(piece.encode("utf-16-le")) // 2
                    absolute.append((row, lines.position((row, col)).character,
                                     length, token_index[category], modifiers))
                byte_offset += len(piece.encode("utf-8")) + 1
            return
        length = end_position.character - start_position.character
        if length > 0:
            absolute.append((start_position.line, start_position.character,
                             length, token_index[category], modifiers))

    def visit(node) -> None:
        node_type = node.type.lower()
        raw = source[node.start_byte:node.end_byte].decode("utf-8", "replace")
        key = (node.start_byte, node.end_byte)

        symbol = declarations.get(key)
        if symbol is not None:
            category = symbol_types.get(symbol.kind, "variable")
            modifiers = 1 << modifier_index["declaration"]
            if symbol.kind == "constant":
                modifiers |= 1 << modifier_index["readonly"]
            add(node, category, modifiers)
            return

        reference = references.get(key)
        if reference is not None:
            symbol = symbols.get(reference.symbol_id)
            category = (symbol_types.get(symbol.kind, "variable")
                        if symbol is not None else "variable")
            add(node, category)
            return

        if "comment" in node_type:
            add(node, "comment")
            return
        if node_type in {"string", "string_literal", "quoted_string"}:
            add(node, "string")
            return
        if node_type in {"integer", "number", "numeric_literal", "hex_number",
                         "binary_number"} or "number" in node_type:
            add(node, "number")
            return

        if node.child_count == 0:
            if node.type == "identifier":
                parent = node.parent
                is_call_target = False
                if parent is not None and parent.type == "postfix_expr":
                    children = parent.children
                    is_call_target = any(
                        child.start_byte == node.start_byte
                        and child.end_byte == node.end_byte
                        and index + 1 < len(children)
                        and children[index + 1].type == "paren_or_args"
                        for index, child in enumerate(children)
                    )
                category = (
                    "function"
                    if is_call_target and raw.upper() in builtin_names
                    else "variable"
                )
                add(node, category)
                return
            if node.type.isupper() and node.type.replace("_", "").isalnum():
                add(node, "keyword")
                return
            if raw in {"+", "-", "*", "/", "%", "=", "\\", "\\\\",
                       "<", ">", "<=", ">=", "\\=", "~", "&", "|", "^"}:
                add(node, "operator")
            return

        for child in node.children:
            visit(child)

    visit(tree.root_node)
    absolute.sort(key=lambda item: (item[0], item[1], item[2]))

    encoded: list[int] = []
    previous_line = 0
    previous_character = 0
    for row, character, length, category, modifiers in absolute:
        delta_line = row - previous_line
        delta_character = (character - previous_character
                           if delta_line == 0 else character)
        encoded.extend((delta_line, delta_character, length, category, modifiers))
        previous_line = row
        previous_character = character
    return encoded

def definitions_at(
    tree: Tree,
    text: str,
    word: str,
    uri: str,
) -> list[types.Location]:
    """Resolve a word to same-file definition locations."""
    return _definition_locations(tree, text, word, uri)


def definition_at(
    tree: Tree,
    text: str,
    point: tuple[int, int],
    uri: str,
) -> list[types.Location]:
    """Resolve the definition at a source position."""
    row, col = point
    lines = text.split("\n")

    if row < 0 or row >= len(lines):
        return []

    line = lines[row]
    if col < 0 or col >= len(line):
        return []

    byte_col = len(line[:col].encode("utf-8"))
    byte_end = byte_col + len(line[col].encode("utf-8"))

    node = tree.root_node.descendant_for_point_range(
        (row, byte_col),
        (row, byte_end),
    )

    while node is not None and node.type not in {"identifier", "string"}:
        node = node.parent

    if node is None:
        return []

    name = _node_text(node, text)
    if not name:
        return []

    # A dot-prefixed identifier denotes a class reference.
    if node.type == "identifier" and name.startswith("."):
        return _definition_locations(
            tree,
            text,
            name[1:],
            uri,
            kinds={"class_directive"},
        )

    parent = node.parent

    if parent is None or parent.type != "message_part":
        return _definition_locations(tree, text, name, uri)

    message = parent.parent
    if message is None:
        return []

    children = message.named_children
    if not children:
        return []

    receiver = children[0]
    if receiver.type != "identifier":
        return []

    receiver_name = _node_text(receiver, text)

    # Ordinary method sends are represented by message_assignment.
    if message.type != "message_assignment":
        return []

    model = build_semantic_model(tree, text)
    variable_classes = infer_variable_classes(tree, text)

    top_node = _top_level_node(node)

    current_class_scope = None
    current_body_scope = None
    scope_id = model.root_scope_id

    for candidate in tree.root_node.named_children:
        if candidate.type == "class_directive":
            current_class_scope = f"scope:class:{candidate.start_byte}"
            current_body_scope = None
        elif candidate.type == "method_directive":
            current_body_scope = f"scope:method:{candidate.start_byte}"
        elif candidate.type == "routine_directive":
            current_body_scope = f"scope:routine:{candidate.start_byte}"

        if candidate == top_node:
            scope_id = (
                current_body_scope
                or current_class_scope
                or model.root_scope_id
            )
            break

    owner_class = variable_classes.get(
        (scope_id, receiver_name.lower())
    )
    if owner_class is None:
        return []

    return _definition_locations(
        tree,
        text,
        name,
        uri,
        kinds={"method_directive"},
        owner_class=owner_class,
    )


def word_at(text: str, point: tuple[int, int]) -> str:
    """Rexx identifier under a (row, char-col) point.

    ``str.isidentifier``-style scan, extended with ``.`` so compound
    variables (``queue.pfx``) resolve to their full name.
    """
    table = _Lines(text)
    lines = table.lines
    row, col = point
    if row < 0 or row >= len(lines):
        return ""
    line = lines[row]
    if col >= len(line):
        col = len(line) - 1
    if col < 0 or not _is_word(line[col]):
        return ""
    start = col
    while start > 0 and _is_word(line[start - 1]):
        start -= 1
    end = col
    while end + 1 < len(line) and _is_word(line[end + 1]):
        end += 1
    return line[start:end + 1]


def _is_word(ch: str) -> bool:
    return ch.isalnum() or ch in "_.!?*"


def references_at(
    tree: Tree,
    text: str,
    point: tuple[int, int],
    uri: str,
    include_declaration: bool = True,
) -> list[types.Location]:
    """Find same-file references for the symbol at a source position."""
    symbol = symbol_at(tree, text, point)
    if symbol is None:
        return []

    lines = _Lines(text)
    out: list[types.Location] = []

    if include_declaration:
        source_range = symbol.declaration
        out.append(types.Location(
            uri=uri,
            range=lines.range(
                source_range.start_point,
                source_range.end_point,
            ),
        ))

    for reference in collect_references(tree, text):
        if reference.symbol_id != symbol.id:
            continue

        source_range = reference.range
        out.append(types.Location(
            uri=uri,
            range=lines.range(
                source_range.start_point,
                source_range.end_point,
            ),
        ))

    return out


def document_highlights_at(
    tree: Tree,
    text: str,
    point: tuple[int, int],
) -> list[types.DocumentHighlight]:
    """Return same-document highlights for a resolved semantic symbol.

    Declarations are writes; resolved name references are reads. The
    current semantic resolver deliberately limits this to navigable
    declarations and references, rather than guessing at variable usage.
    """
    symbol = symbol_at(tree, text, point)
    if symbol is None:
        return []

    lines = _Lines(text)
    declaration = symbol.declaration
    highlights = [types.DocumentHighlight(
        range=lines.range(
            declaration.start_point, declaration.end_point
        ),
        kind=types.DocumentHighlightKind.Write,
    )]

    for reference in collect_references(tree, text):
        if reference.symbol_id != symbol.id:
            continue
        source_range = reference.range
        highlights.append(types.DocumentHighlight(
            range=lines.range(
                source_range.start_point, source_range.end_point
            ),
            kind=types.DocumentHighlightKind.Read,
        ))

    highlights.sort(key=lambda item: (
        item.range.start.line, item.range.start.character,
        item.range.end.line, item.range.end.character,
    ))
    return highlights



def signature_help_at(
    tree: Tree,
    text: str,
    point: tuple[int, int],
) -> types.SignatureHelp | None:
    """Return signature help for a resolved CALL to a local routine.

    Rexx routine parameters are declared by USE ARG inside the routine
    body. This intentionally supports only unambiguous, same-document
    CALL targets; function-style calls and unresolved names are omitted.
    """
    row, col = point
    lines = text.split("\n")
    if row < 0 or row >= len(lines) or col < 0 or col > len(lines[row]):
        return None

    byte_col = len(lines[row][:col].encode("utf-8"))
    byte_end = byte_col
    if col < len(lines[row]):
        byte_end += len(lines[row][col].encode("utf-8"))
    node = tree.root_node.descendant_for_point_range(
        (row, byte_col), (row, byte_end)
    )
    call_node = node
    while call_node is not None and call_node.type != "call_instruction":
        call_node = call_node.parent
    if call_node is None:
        return None

    source = text.encode("utf-8")
    call_text = source[call_node.start_byte:call_node.end_byte].decode("utf-8")
    match = re.match(
        r"(?is)^\s*CALL\s+([A-Za-z_!?][A-Za-z0-9_!?]*)(?![A-Za-z0-9_!?])",
        call_text,
    )
    if match is None:
        return None

    target_start = call_node.start_byte + len(
        call_text[:match.start(1)].encode("utf-8")
    )
    target_end = target_start + len(match.group(1).encode("utf-8"))
    reference = next((
        item for item in collect_references(tree, text)
        if item.role == "routine_call"
        and item.range.start_byte == target_start
        and item.range.end_byte == target_end
        and item.symbol_id is not None
    ), None)
    if reference is None:
        return None

    model = build_semantic_model(tree, text)
    symbol = next((
        item for item in model.symbols if item.id == reference.symbol_id
    ), None)
    if symbol is None or symbol.kind != "routine":
        return None

    declaration = next((
        item for item in tree.root_node.named_children
        if item.type == "routine_directive"
        and item.start_byte <= symbol.declaration.start_byte <= item.end_byte
    ), None)
    if declaration is None:
        return None

    # Routine bodies are represented as following top-level siblings.
    body_end = len(source)
    for item in tree.root_node.named_children:
        if item.start_byte <= declaration.end_byte:
            continue
        if item.type in {"routine_directive", "class_directive"}:
            body_end = item.start_byte
            break

    body = source[declaration.end_byte:body_end].decode("utf-8")
    use_arg = re.search(r"(?im)^\s*USE\s+ARG\b([^\r\n]*)", body)
    parameters: list[str] = []
    if use_arg:
        # Each comma-delimited argument contributes its leading variable;
        # defaults and expressions are deliberately not included.
        for part in use_arg.group(1).split(","):
            parameter = re.match(r"\s*([A-Za-z_!?][A-Za-z0-9_!?]*)", part)
            if parameter:
                parameters.append(parameter.group(1))

    active_offset = (
        len("\n".join(lines[:row]).encode("utf-8"))
        + (1 if row else 0)
        + byte_col
    )
    argument_text = source[target_end:active_offset].decode("utf-8", errors="replace")
    active_parameter = _count_top_level_commas(argument_text)
    if parameters:
        active_parameter = min(active_parameter, len(parameters) - 1)
    else:
        active_parameter = 0

    signature_label = f"{symbol.name}({', '.join(parameters)})"
    signature = types.SignatureInformation(
        label=signature_label,
        documentation=f"Routine `{symbol.name}` declared in this document.",
        parameters=[
            types.ParameterInformation(label=name)
            for name in parameters
        ],
    )
    return types.SignatureHelp(
        signatures=[signature],
        active_signature=0,
        active_parameter=active_parameter,
    )


def _count_top_level_commas(text: str) -> int:
    """Count argument separators, ignoring nested expressions and strings."""
    depth = 0
    commas = 0
    quote: str | None = None
    index = 0
    while index < len(text):
        char = text[index]
        if quote is not None:
            if char == quote:
                if index + 1 < len(text) and text[index + 1] == quote:
                    index += 1
                else:
                    quote = None
        elif char in "'\"":
            quote = char
        elif char in "([{":
            depth += 1
        elif char in ")]}" and depth:
            depth -= 1
        elif char == "," and depth == 0:
            commas += 1
        index += 1
    return commas

def rename_edits_at(
    tree: Tree,
    text: str,
    point: tuple[int, int],
    new_name: str,
) -> list[types.TextEdit]:
    """Build same-file rename edits for the symbol at a source position."""
    if not _is_valid_symbol(new_name):
        return []

    symbol = symbol_at(tree, text, point)
    if symbol is None or symbol.name.lower() == new_name.lower():
        return []

    lines = _Lines(text)
    source_range = symbol.declaration

    # Preserve quotes around string-valued declarations, such as class names.
    raw_declaration = text.encode("utf-8")[
        source_range.start_byte:source_range.end_byte
    ].decode("utf-8")

    declaration_name = new_name
    if (
        len(raw_declaration) >= 2
        and raw_declaration[0] in {"'", '"'}
        and raw_declaration[-1] == raw_declaration[0]
    ):
        declaration_name = raw_declaration[0] + new_name + raw_declaration[-1]

    edits = [
        types.TextEdit(
            range=lines.range(
                source_range.start_point,
                source_range.end_point,
            ),
            new_text=declaration_name,
        )
    ]

    for reference in collect_references(tree, text):
        if reference.symbol_id != symbol.id:
            continue

        source_range = reference.range
        edits.append(types.TextEdit(
            range=lines.range(
                source_range.start_point,
                source_range.end_point,
            ),
            new_text=new_name,
        ))

    return edits


def _is_valid_symbol(name: str) -> bool:
    if not name:
        return False
    if not re.match(r"^[A-Za-z_.!?*][A-Za-z0-9_.!?*]*$", name):
        return False
    return True


def _walk(node: Node):
    yield node
    for child in node.children:
        yield from _walk(child)


def _collect_structure_warnings(tree: Tree, text: str) -> list[types.Diagnostic]:
    lines = _Lines(text)
    warnings: list[types.Diagnostic] = []
    for node in _walk(tree.root_node):
        if node.type != "select_statement":
            continue
        has_otherwise = any(ch.type == "otherwise_clause" for ch in node.children)
        if has_otherwise:
            continue
        warnings.append(types.Diagnostic(
            range=lines.range(
                (node.start_point.row, node.start_point.column),
                (node.end_point.row, node.end_point.column),
            ),
            message="SELECT without OTHERWISE clause",
            severity=types.DiagnosticSeverity.Warning,
            source="rexx-lsp",
            code="select-without-otherwise",
        ))
    return warnings
