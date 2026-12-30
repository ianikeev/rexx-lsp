# SPDX-License-Identifier: GPL-3.0-or-later
"""
Semantic model for Rexx and ooRexx documents.

This module defines declarations, scopes, and references, and builds
the initial semantic model from a Tree-sitter syntax tree.
"""

from __future__ import annotations

from dataclasses import dataclass

from tree_sitter import Node, Tree

def directive_name(node: Node, text: str) -> str | None:
    """Return a directive's name, with surrounding string quotes removed."""
    name_node = node.child_by_field_name("name")
    if name_node is None:
        return None

    raw = text.encode("utf-8")[
        name_node.start_byte:name_node.end_byte
    ].decode("utf-8")

    if (
        name_node.type == "string"
        and len(raw) >= 2
        and raw[0] == raw[-1]
        and raw[0] in "'\""
    ):
        raw = raw[1:-1]

    return raw or None

type SymbolId = str
type ScopeId = str


@dataclass(frozen=True)
class SourceRange:
    """A source range using Tree-sitter byte offsets and points."""

    start_byte: int
    end_byte: int
    start_point: tuple[int, int]
    end_point: tuple[int, int]


@dataclass(frozen=True)
class Symbol:
    """A declaration in the semantic model."""

    id: SymbolId
    name: str
    kind: str
    declaration: SourceRange
    scope_id: ScopeId


@dataclass(frozen=True)
class Scope:
    """A semantic scope and its relationship to other scopes."""

    id: ScopeId
    kind: str
    parent_id: ScopeId | None = None
    owner_symbol_id: SymbolId | None = None
    symbol_ids: tuple[SymbolId, ...] = ()


@dataclass(frozen=True)
class Reference:
    """An occurrence of a name, optionally resolved to a symbol."""

    range: SourceRange
    role: str
    symbol_id: SymbolId | None = None



@dataclass(frozen=True)
class SemanticModel:
    """Semantic information collected for one document snapshot."""

    root_scope_id: ScopeId
    symbols: tuple[Symbol, ...] = ()
    scopes: tuple[Scope, ...] = ()
    references: tuple[Reference, ...] = ()

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        """Raise ValueError if the model contains inconsistent relationships."""
        symbols = {symbol.id: symbol for symbol in self.symbols}
        scopes = {scope.id: scope for scope in self.scopes}

        if len(symbols) != len(self.symbols):
            raise ValueError("Duplicate symbol ID")

        if len(scopes) != len(self.scopes):
            raise ValueError("Duplicate scope ID")

        root = scopes.get(self.root_scope_id)
        if root is None:
            raise ValueError("Root scope does not exist")

        if root.parent_id is not None:
            raise ValueError("Root scope must not have a parent")

        memberships: set[SymbolId] = set()

        for symbol in self.symbols:
            if symbol.scope_id not in scopes:
                raise ValueError(
                    f"Symbol {symbol.id!r} refers to unknown scope "
                    f"{symbol.scope_id!r}"
                )

        for scope in self.scopes:
            if scope.parent_id is not None and scope.parent_id not in scopes:
                raise ValueError(
                    f"Scope {scope.id!r} refers to unknown parent "
                    f"{scope.parent_id!r}"
                )

            if (
                scope.owner_symbol_id is not None
                and scope.owner_symbol_id not in symbols
            ):
                raise ValueError(
                    f"Scope {scope.id!r} refers to unknown owner symbol "
                    f"{scope.owner_symbol_id!r}"
                )

            for symbol_id in scope.symbol_ids:
                if symbol_id not in symbols:
                    raise ValueError(
                        f"Scope {scope.id!r} refers to unknown symbol "
                        f"{symbol_id!r}"
                    )

                if symbol_id in memberships:
                    raise ValueError(
                        f"Symbol {symbol_id!r} belongs to multiple scopes"
                    )

                if symbols[symbol_id].scope_id != scope.id:
                    raise ValueError(
                        f"Symbol {symbol_id!r} declares scope "
                        f"{symbols[symbol_id].scope_id!r}, not {scope.id!r}"
                    )

                memberships.add(symbol_id)

        for symbol in self.symbols:
            if symbol.id not in memberships:
                raise ValueError(
                    f"Symbol {symbol.id!r} is missing from its scope"
                )

        for reference in self.references:
            if (
                reference.symbol_id is not None
                and reference.symbol_id not in symbols
            ):
                raise ValueError(
                    f"Reference refers to unknown symbol "
                    f"{reference.symbol_id!r}"
                )

        # Every scope must ultimately descend from the root. This also
        # detects cycles in the parent relationships.
        for scope in self.scopes:
            visited: set[ScopeId] = set()
            current = scope

            while current.id != self.root_scope_id:
                if current.id in visited:
                    raise ValueError(
                        f"Cycle in scope hierarchy involving {current.id!r}"
                    )

                visited.add(current.id)

                if current.parent_id is None:
                    raise ValueError(
                        f"Scope {scope.id!r} is not connected to the root"
                    )

                current = scopes[current.parent_id]


# Tree-sitter declaration node -> semantic symbol kind.
_DECLARATION_KINDS = {
    "class_directive": "class",
    "method_directive": "method",
    "routine_directive": "routine",
    "attribute_directive": "attribute",
    "constant_directive": "constant",
    "label": "label",
}


def _source_range(node) -> SourceRange:
    return SourceRange(
        start_byte=node.start_byte,
        end_byte=node.end_byte,
        start_point=(node.start_point.row, node.start_point.column),
        end_point=(node.end_point.row, node.end_point.column),
    )


def _declaration_name(node, text: str) -> tuple[str, SourceRange] | None:
    """Return a declaration's name and the name's source range."""
    name_node = node.child_by_field_name("name")
    if name_node is None:
        return None

    name = directive_name(node, text)
    if name is None:
        return None

    return name, _source_range(name_node)


def _node_text(node, source: bytes) -> str:
    return source[node.start_byte:node.end_byte].decode("utf-8")


def _top_level_node(node):
    """Return the direct child of the program containing node."""
    while node.parent is not None and node.parent.parent is not None:
        node = node.parent
    return node


def _reference_range(node, *, strip_leading_dot: bool = False) -> SourceRange:
    """Return an identifier range, optionally excluding its leading dot."""
    result = _source_range(node)

    if not strip_leading_dot:
        return result

    return SourceRange(
        start_byte=result.start_byte + 1,
        end_byte=result.end_byte,
        start_point=(
            result.start_point[0],
            result.start_point[1] + 1,
        ),
        end_point=result.end_point,
    )


def build_semantic_model(tree: Tree, text: str) -> SemanticModel:
    """Build the initial declaration and scope model for a document.

    The grammar represents ooRexx directives and labels as top-level
    named nodes. Their semantic ownership is reconstructed from their
    order, following the existing document-symbol outline rules.
    """
    symbols: list[Symbol] = []
    scopes: list[Scope] = []

    # Mutable scope records are used while collecting memberships.
    scope_records: dict[ScopeId, dict] = {}

    def add_scope(
        scope_id: ScopeId,
        kind: str,
        parent_id: ScopeId | None = None,
        owner_symbol_id: SymbolId | None = None,
    ) -> None:
        scope_records[scope_id] = {
            "kind": kind,
            "parent_id": parent_id,
            "owner_symbol_id": owner_symbol_id,
            "symbol_ids": [],
        }

    def add_symbol(
        node,
        kind: str,
        scope_id: ScopeId,
    ) -> Symbol | None:
        declaration = _declaration_name(node, text)
        if declaration is None:
            return None

        name, name_range = declaration
        symbol_id = f"symbol:{kind}:{node.start_byte}"

        symbol = Symbol(
            id=symbol_id,
            name=name,
            kind=kind,
            declaration=name_range,
            scope_id=scope_id,
        )
        symbols.append(symbol)
        scope_records[scope_id]["symbol_ids"].append(symbol_id)
        return symbol

    root_scope_id = "scope:document"
    add_scope(root_scope_id, "document")

    current_class_scope: ScopeId | None = None
    current_body_scope: ScopeId | None = None

    for node in tree.root_node.named_children:
        kind = _DECLARATION_KINDS.get(node.type)
        if kind is None:
            continue

        if kind == "class":
            symbol = add_symbol(node, kind, root_scope_id)
            if symbol is None:
                continue

            current_class_scope = f"scope:class:{node.start_byte}"
            add_scope(
                current_class_scope,
                "class",
                parent_id=root_scope_id,
                owner_symbol_id=symbol.id,
            )
            current_body_scope = None

        elif kind == "method":
            parent_scope = current_class_scope or root_scope_id
            symbol = add_symbol(node, kind, parent_scope)
            if symbol is None:
                continue

            current_body_scope = f"scope:method:{node.start_byte}"
            add_scope(
                current_body_scope,
                "method",
                parent_id=parent_scope,
                owner_symbol_id=symbol.id,
            )

        elif kind == "routine":
            symbol = add_symbol(node, kind, root_scope_id)
            if symbol is None:
                continue

            current_body_scope = f"scope:routine:{node.start_byte}"
            add_scope(
                current_body_scope,
                "routine",
                parent_id=root_scope_id,
                owner_symbol_id=symbol.id,
            )

        elif kind in ("attribute", "constant"):
            parent_scope = current_class_scope or root_scope_id
            add_symbol(node, kind, parent_scope)

        else:  # label
            parent_scope = (
                current_body_scope
                or current_class_scope
                or root_scope_id
            )
            add_symbol(node, kind, parent_scope)

    for scope_id, record in scope_records.items():
        scopes.append(
            Scope(
                id=scope_id,
                kind=record["kind"],
                parent_id=record["parent_id"],
                owner_symbol_id=record["owner_symbol_id"],
                symbol_ids=tuple(record["symbol_ids"]),
            )
        )

    return SemanticModel(
        root_scope_id=root_scope_id,
        symbols=tuple(symbols),
        scopes=tuple(scopes),
    )


def _constructor_class(node: Node, source: bytes) -> str | None:
    """Return the class name for a direct .Class~new() expression."""
    if node.type == "expr":
        children = node.named_children
        if len(children) != 1:
            return None
        node = children[0]

    if node.type != "postfix_expr":
        return None

    children = node.named_children
    if len(children) < 2:
        return None

    class_node, message_node = children[:2]

    if class_node.type != "identifier":
        return None

    class_name = _node_text(class_node, source)
    if not class_name.startswith("."):
        return None

    if message_node.type != "message_part":
        return None

    selector = message_node.named_children
    if not selector or _node_text(selector[0], source).lower() != "new":
        return None

    return class_name[1:]


def infer_variable_classes(
    tree: Tree,
    text: str,
) -> dict[tuple[ScopeId, str], str]:
    """Infer variable classes from direct constructor assignments."""
    model = build_semantic_model(tree, text)
    classes: dict[tuple[ScopeId, str], str] = {}
    source = text.encode("utf-8")

    current_class_scope: ScopeId | None = None
    current_body_scope: ScopeId | None = None

    for node in tree.root_node.named_children:
        if node.type == "class_directive":
            current_class_scope = f"scope:class:{node.start_byte}"
            current_body_scope = None
        elif node.type == "method_directive":
            current_body_scope = f"scope:method:{node.start_byte}"
        elif node.type == "routine_directive":
            current_body_scope = f"scope:routine:{node.start_byte}"

        if node.type != "assignment":
            continue

        name_node = node.child_by_field_name("name")
        value_node = node.child_by_field_name("value")
        if name_node is None or value_node is None:
            continue

        scope_id = (
            current_body_scope
            or current_class_scope
            or model.root_scope_id
        )
        name = _node_text(name_node, source).lower()
        key = (scope_id, name)
        class_name = _constructor_class(value_node, source)

        if class_name is None:
            classes.pop(key, None)
        else:
            classes[key] = class_name

    return classes


def collect_references(tree: Tree, text: str) -> tuple[Reference, ...]:
    """Collect and conservatively resolve navigable name references.

    Recognized roles:
      - routine_call
      - label_target
      - class_reference
      - method_selector
    """
    model = build_semantic_model(tree, text)

    symbols_by_id = {symbol.id: symbol for symbol in model.symbols}

    routines: dict[str, list[Symbol]] = {}
    classes: dict[str, list[Symbol]] = {}
    labels: dict[tuple[ScopeId, str], list[Symbol]] = {}

    class_names_by_scope = {
        scope.id: symbols_by_id[scope.owner_symbol_id].name
        for scope in model.scopes
        if (
            scope.kind == "class"
            and scope.owner_symbol_id in symbols_by_id
        )
    }

    methods: dict[tuple[str, str], list[Symbol]] = {}

    for symbol in model.symbols:
        if symbol.kind != "method":
            continue

        owner_class = class_names_by_scope.get(symbol.scope_id)
        if owner_class is not None:
            key = (owner_class.lower(), symbol.name.lower())
            methods.setdefault(key, []).append(symbol)

    variable_classes = infer_variable_classes(tree, text)

    for symbol in model.symbols:
        name = symbol.name.lower()

        if symbol.kind == "routine":
            routines.setdefault(name, []).append(symbol)
        elif symbol.kind == "class":
            classes.setdefault(name, []).append(symbol)
        elif symbol.kind == "label":
            labels.setdefault((symbol.scope_id, name), []).append(symbol)

    # Reconstruct the active body scope for each top-level syntax node.
    # This follows the same ordering rules as build_semantic_model().
    scopes_by_node: dict[tuple[int, int, str], ScopeId] = {}
    current_class_scope: ScopeId | None = None
    current_body_scope: ScopeId | None = None

    for top_node in tree.root_node.named_children:
        if top_node.type == "class_directive":
            symbol_id = f"symbol:class:{top_node.start_byte}"
            symbol = symbols_by_id.get(symbol_id)
            current_class_scope = (
                f"scope:class:{top_node.start_byte}"
                if symbol is not None
                else None
            )
            current_body_scope = None

        elif top_node.type == "method_directive":
            current_body_scope = f"scope:method:{top_node.start_byte}"

        elif top_node.type == "routine_directive":
            current_body_scope = f"scope:routine:{top_node.start_byte}"

        active_scope = (
            current_body_scope
            or current_class_scope
            or model.root_scope_id
        )

        scopes_by_node[
            (top_node.start_byte, top_node.end_byte, top_node.type)
        ] = active_scope

    source = text.encode("utf-8")
    references: list[Reference] = []

    def visit(node) -> None:
        if node.type == "identifier":
            parent = node.parent
            role: str | None = None
            symbol_id: SymbolId | None = None
            source_range = _reference_range(node)

            if parent is not None and parent.type == "call_instruction":
                role = "routine_call"
                name = _node_text(node, source).lower()
                matches = routines.get(name, [])
                if len(matches) == 1:
                    symbol_id = matches[0].id

            elif parent is not None and parent.type == "signal_instruction":
                role = "label_target"
                name = _node_text(node, source).lower()
                top_node = _top_level_node(node)
                scope_id = scopes_by_node.get(
                    (top_node.start_byte, top_node.end_byte, top_node.type)
                )
                matches = (
                    labels.get((scope_id, name), [])
                    if scope_id is not None
                    else []
                )
                if len(matches) == 1:
                    symbol_id = matches[0].id

            elif parent is not None and parent.type == "message_part":
                role = "method_selector"

                if _node_text(node, source).lower() != "new":
                    message = parent.parent

                    if (
                        message is not None
                        and message.type == "message_assignment"
                        and message.named_children
                    ):
                        receiver = message.named_children[0]

                        if receiver.type == "identifier":
                            top_node = _top_level_node(node)
                            scope_id = scopes_by_node.get(
                                (top_node.start_byte, top_node.end_byte, top_node.type)
                            )
                            owner_class = (
                                variable_classes.get(
                                    (scope_id, _node_text(receiver, source).lower())
                                )
                                if scope_id is not None
                                else None
                            )
                            if owner_class is not None:
                                matches = methods.get(
                                    (
                                        owner_class.lower(),
                                     _node_text(node, source).lower()
                                    ),
                                    [],
                                )

                                if len(matches) == 1:
                                    symbol_id = matches[0].id
            else:
                value = _node_text(node, source)
                if value.startswith(".") and len(value) > 1:
                    role = "class_reference"
                    source_range = _reference_range(
                        node,
                        strip_leading_dot=True,
                    )
                    matches = classes.get(value[1:].lower(), [])
                    if len(matches) == 1:
                        symbol_id = matches[0].id

            if role is not None:
                references.append(
                    Reference(
                        range=source_range,
                        role=role,
                        symbol_id=symbol_id,
                    )
                )

        for child in node.named_children:
            visit(child)

    visit(tree.root_node)
    return tuple(references)
