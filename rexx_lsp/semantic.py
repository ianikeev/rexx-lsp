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
