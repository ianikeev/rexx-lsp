# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for the semantic model data structures."""

import pytest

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



import pytest


def make_valid_model() -> SemanticModel:
    declaration = SourceRange(0, 10, (0, 0), (0, 10))
    symbol = Symbol(
        id="class-1",
        name="BuildConfig",
        kind="class",
        declaration=declaration,
        scope_id="document",
    )
    document = Scope(
        id="document",
        kind="document",
        symbol_ids=("class-1",),
    )
    class_scope = Scope(
        id="class-scope-1",
        kind="class",
        parent_id="document",
        owner_symbol_id="class-1",
    )

    return SemanticModel(
        root_scope_id="document",
        symbols=(symbol,),
        scopes=(document, class_scope),
    )


def test_valid_model_passes_validation():
    model = make_valid_model()
    model.validate()


def test_model_rejects_missing_root_scope():
    with pytest.raises(ValueError, match="Root scope does not exist"):
        SemanticModel(root_scope_id="missing")


def test_model_rejects_symbol_with_unknown_scope():
    symbol = Symbol(
        id="symbol-1",
        name="foo",
        kind="routine",
        declaration=SourceRange(0, 3, (0, 0), (0, 3)),
        scope_id="missing",
    )

    with pytest.raises(ValueError, match="unknown scope"):
        SemanticModel(
            root_scope_id="document",
            symbols=(symbol,),
            scopes=(Scope(id="document", kind="document"),),
        )


def test_model_rejects_inconsistent_scope_membership():
    symbol = Symbol(
        id="symbol-1",
        name="foo",
        kind="routine",
        declaration=SourceRange(0, 3, (0, 0), (0, 3)),
        scope_id="document",
    )

    with pytest.raises(ValueError, match="missing from its scope"):
        SemanticModel(
            root_scope_id="document",
            symbols=(symbol,),
            scopes=(Scope(id="document", kind="document"),),
        )


def test_model_rejects_unknown_reference_target():
    reference = Reference(
        range=SourceRange(0, 3, (0, 0), (0, 3)),
        role="routine-call",
        symbol_id="missing",
    )

    with pytest.raises(ValueError, match="unknown symbol"):
        SemanticModel(
            root_scope_id="document",
            scopes=(Scope(id="document", kind="document"),),
            references=(reference,),
        )


def test_model_rejects_scope_hierarchy_cycle():
    scopes = (
        Scope(id="document", kind="document"),
        Scope(id="first", kind="routine", parent_id="second"),
        Scope(id="second", kind="procedure", parent_id="first"),
    )

    with pytest.raises(ValueError, match="Cycle in scope hierarchy"):
        SemanticModel(root_scope_id="document", scopes=scopes)


def test_model_rejects_duplicate_symbol_ids():
    declaration = SourceRange(0, 3, (0, 0), (0, 3))
    first = Symbol("same", "foo", "routine", declaration, "document")
    second = Symbol("same", "bar", "routine", declaration, "document")

    with pytest.raises(ValueError, match="Duplicate symbol ID"):
        SemanticModel(
            root_scope_id="document",
            symbols=(first, second),
            scopes=(
                Scope(
                    id="document",
                    kind="document",
                    symbol_ids=("same",),
                ),
            ),
        )
