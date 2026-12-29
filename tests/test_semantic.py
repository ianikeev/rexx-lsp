# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for the semantic model data structures."""

from rexx_lsp.semantic import (
    Reference,
    Scope,
    SemanticModel,
    SourceRange,
    Symbol,
)


def test_symbol_identity_is_independent_of_name():
    declaration = SourceRange(0, 10, (0, 0), (0, 10))

    first = Symbol(
        id="symbol-1",
        name="shared",
        kind="method",
        declaration=declaration,
        scope_id="class-1",
    )
    second = Symbol(
        id="symbol-2",
        name="shared",
        kind="method",
        declaration=declaration,
        scope_id="class-2",
    )

    assert first.name == second.name
    assert first.id != second.id


def test_scope_records_parent_and_owner():
    scope = Scope(
        id="method-1",
        kind="method",
        parent_id="class-1",
        owner_symbol_id="symbol-1",
        symbol_ids=("symbol-2",),
    )

    assert scope.parent_id == "class-1"
    assert scope.owner_symbol_id == "symbol-1"
    assert scope.symbol_ids == ("symbol-2",)


def test_reference_can_be_unresolved():
    reference = Reference(
        range=SourceRange(12, 18, (1, 0), (1, 6)),
        role="method-selector",
    )

    assert reference.symbol_id is None
    assert reference.role == "method-selector"


def test_semantic_model_groups_its_components():
    source_range = SourceRange(0, 10, (0, 0), (0, 10))
    symbol = Symbol(
        id="symbol-1",
        name="BuildConfig",
        kind="class",
        declaration=source_range,
        scope_id="document",
    )
    scope = Scope(
        id="document",
        kind="document",
        symbol_ids=("symbol-1",),
    )
    reference = Reference(
        range=SourceRange(20, 31, (2, 0), (2, 11)),
        role="class-reference",
        symbol_id="symbol-1",
    )

    model = SemanticModel(
        root_scope_id="document",
        symbols=(symbol,),
        scopes=(scope,),
        references=(reference,),
    )

    assert model.root_scope_id == "document"
    assert model.symbols == (symbol,)
    assert model.scopes == (scope,)
    assert model.references == (reference,)
