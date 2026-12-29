# SPDX-License-Identifier: GPL-3.0-or-later
"""
Semantic model for Rexx and ooRexx documents.

This module defines the data structures used to represent declarations,
scopes, and references. It does not perform parsing or name resolution.
"""

from __future__ import annotations

from dataclasses import dataclass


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
