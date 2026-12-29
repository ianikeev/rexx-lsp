# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for the semantic model data structures."""

import pytest

from rexx_lsp.semantic import (
    Reference,
    Scope,
    SemanticModel,
    SourceRange,
    Symbol,
    build_semantic_model,
    collect_references,
)

from conftest import OO_SAMPLE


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


def test_build_semantic_model_collects_declarations(parse):
    model = build_semantic_model(parse(OO_SAMPLE), OO_SAMPLE)

    assert [
        (symbol.name, symbol.kind)
        for symbol in model.symbols
    ] == [
        ("Account", "class"),
        ("init", "method"),
        ("deposit", "method"),
        ("balance", "attribute"),
        ("limit", "constant"),
        ("helper", "routine"),
        ("FOO", "routine"),
        ("outer", "label"),
    ]


def test_build_semantic_model_assigns_class_members(parse):
    model = build_semantic_model(parse(OO_SAMPLE), OO_SAMPLE)

    account = next(s for s in model.symbols if s.name == "Account")
    class_scope = next(
        s for s in model.scopes
        if s.owner_symbol_id == account.id
    )

    members = [
        next(s for s in model.symbols if s.id == symbol_id)
        for symbol_id in class_scope.symbol_ids
    ]

    assert [(s.name, s.kind) for s in members] == [
        ("init", "method"),
        ("deposit", "method"),
        ("balance", "attribute"),
        ("limit", "constant"),
    ]


def test_build_semantic_model_keeps_routines_at_document_scope(parse):
    model = build_semantic_model(parse(OO_SAMPLE), OO_SAMPLE)

    root = next(s for s in model.scopes if s.id == model.root_scope_id)
    root_symbols = {
        s.id: s for s in model.symbols
        if s.id in root.symbol_ids
    }

    assert ("Account", "class") in {
        (s.name, s.kind) for s in root_symbols.values()
    }
    assert ("helper", "routine") in {
        (s.name, s.kind) for s in root_symbols.values()
    }
    assert ("FOO", "routine") in {
        (s.name, s.kind) for s in root_symbols.values()
    }


def test_build_semantic_model_assigns_label_to_routine_scope(parse):
    model = build_semantic_model(parse(OO_SAMPLE), OO_SAMPLE)

    label = next(s for s in model.symbols if s.name == "outer")
    routine = next(s for s in model.symbols if s.name == "FOO")
    routine_scope = next(
        s for s in model.scopes
        if s.owner_symbol_id == routine.id
    )

    assert label.scope_id == routine_scope.id
    assert label.id in routine_scope.symbol_ids


def test_build_semantic_model_uses_name_token_range(parse):
    model = build_semantic_model(parse(OO_SAMPLE), OO_SAMPLE)

    account = next(s for s in model.symbols if s.name == "Account")

    assert OO_SAMPLE[
        account.declaration.start_byte:account.declaration.end_byte
    ] == '"Account"'


def test_build_semantic_model_separates_multiple_classes(parse):
    source = """\
::class First
::method first
  return 1
::class Second
::method second
  return 2
"""
    model = build_semantic_model(parse(source), source)

    first = next(s for s in model.symbols if s.name == "First")
    second = next(s for s in model.symbols if s.name == "Second")

    first_scope = next(
        s for s in model.scopes if s.owner_symbol_id == first.id
    )
    second_scope = next(
        s for s in model.scopes if s.owner_symbol_id == second.id
    )

    assert [
        next(s for s in model.symbols if s.id == symbol_id).name
        for symbol_id in first_scope.symbol_ids
    ] == ["first"]

    assert [
        next(s for s in model.symbols if s.id == symbol_id).name
        for symbol_id in second_scope.symbol_ids
    ] == ["second"]


def test_build_semantic_model_handles_method_without_class(parse):
    source = """\
::method standalone
  return 1
"""
    model = build_semantic_model(parse(source), source)

    method = next(s for s in model.symbols if s.name == "standalone")
    root = next(s for s in model.scopes if s.id == model.root_scope_id)
    method_scope = next(
        s for s in model.scopes if s.owner_symbol_id == method.id
    )

    assert method.scope_id == root.id
    assert method.id in root.symbol_ids
    assert method_scope.parent_id == root.id


def test_build_semantic_model_assigns_labels_to_current_scope(parse):
    source = """\
::class First
outside_class_body:
  say 1
::routine helper
inside_routine:
  return 1
"""
    model = build_semantic_model(parse(source), source)

    first = next(s for s in model.symbols if s.name == "First")
    helper = next(s for s in model.symbols if s.name == "helper")
    outside = next(s for s in model.symbols if s.name == "outside_class_body")
    inside = next(s for s in model.symbols if s.name == "inside_routine")

    class_scope = next(
        s for s in model.scopes if s.owner_symbol_id == first.id
    )
    routine_scope = next(
        s for s in model.scopes if s.owner_symbol_id == helper.id
    )

    assert outside.scope_id == class_scope.id
    assert inside.scope_id == routine_scope.id


def test_build_semantic_model_new_class_resets_current_body(parse):
    source = """\
::class First
::method first
  return 1
::class Second
second_label:
  say 2
"""
    model = build_semantic_model(parse(source), source)

    first = next(s for s in model.symbols if s.name == "First")
    second = next(s for s in model.symbols if s.name == "Second")
    label = next(s for s in model.symbols if s.name == "second_label")

    second_scope = next(
        s for s in model.scopes if s.owner_symbol_id == second.id
    )
    first_method = next(s for s in model.symbols if s.name == "first")
    first_method_scope = next(
        s for s in model.scopes if s.owner_symbol_id == first_method.id
    )

    assert label.scope_id == second_scope.id
    assert label.id in second_scope.symbol_ids
    assert label.id not in first_method_scope.symbol_ids


def test_collect_references_classifies_routine_calls(parse):
    text = """\
::routine helper
  return 1
::routine caller
  call helper
"""
    references = collect_references(parse(text), text)

    assert len(references) == 1
    reference = references[0]
    assert reference.role == "routine_call"
    assert reference.symbol_id is not None


def test_collect_references_classifies_label_targets(parse):
    text = """\
::routine caller
  signal done
  done:
  return 1
"""
    references = collect_references(parse(text), text)

    assert len(references) == 1
    reference = references[0]
    assert reference.role == "label_target"
    assert reference.symbol_id is not None


def test_collect_references_does_not_resolve_label_in_another_scope(parse):
    text = """\
::routine first
  done:
  return 1
::routine second
  signal done
  return 1
"""
    references = collect_references(parse(text), text)

    assert len(references) == 1
    assert references[0].role == "label_target"
    assert references[0].symbol_id is None


def test_collect_references_classifies_class_references(parse):
    text = """\
::class BuildConfig
::routine caller
  config = .BuildConfig~new()
"""
    references = collect_references(parse(text), text)

    class_references = [
        reference
        for reference in references
        if reference.role == "class_reference"
    ]

    assert len(class_references) == 1
    reference = class_references[0]
    assert reference.symbol_id is not None
    assert reference.range.start_point == (2, 12)
    assert reference.range.end_point == (2, 23)


def test_collect_references_leaves_method_selectors_unresolved(parse):
    text = """\
::class BuildConfig
::method isValid
  return 1
::routine caller
  config = .BuildConfig~new()
  say config~isValid()
"""
    references = collect_references(parse(text), text)

    method_references = [
        reference
        for reference in references
        if reference.role == "method_selector"
    ]

    assert len(method_references) == 2
    assert all(reference.symbol_id is None for reference in method_references)


def test_collect_references_leaves_unknown_routines_unresolved(parse):
    text = """\
::routine caller
  call missing
"""
    references = collect_references(parse(text), text)

    assert len(references) == 1
    assert references[0].role == "routine_call"
    assert references[0].symbol_id is None


def test_collect_references_leaves_ambiguous_routines_unresolved(parse):
    text = """\
::routine helper
  return 1
::routine helper
  return 2
::routine caller
  call helper
"""
    references = collect_references(parse(text), text)

    assert len(references) == 1
    assert references[0].role == "routine_call"
    assert references[0].symbol_id is None


def test_collect_references_resolves_method_selector(parse):
    text = """\
::class BuildConfig
::method isValid
  return 1

config = .BuildConfig~new()
config~isValid()
"""
    model = build_semantic_model(parse(text), text)
    references = collect_references(parse(text), text)

    method_references = [
        reference
        for reference in references
        if reference.role == "method_selector"
        and reference.range.start_point[0] == 5
    ]

    method = next(
        symbol for symbol in model.symbols
        if symbol.kind == "method" and symbol.name == "isValid"
    )

    assert len(method_references) == 1
    assert method_references[0].symbol_id == method.id


def test_collect_references_resolves_method_by_receiver_class(parse):
    text = """\
::class FirstClass
::method shared
  return 1

::class SecondClass
::method shared
  return 2

first = .FirstClass~new()
second = .SecondClass~new()
first~shared()
second~shared()
"""
    model = build_semantic_model(parse(text), text)
    references = collect_references(parse(text), text)

    method_references = [
        reference
        for reference in references
        if reference.role == "method_selector"
        and reference.range.start_point[0] in (10, 11)
    ]

    methods = {
        symbol.scope_id: symbol
        for symbol in model.symbols
        if symbol.kind == "method"
    }
    classes = {
        scope.id: model_symbol.name
        for scope in model.scopes
        if scope.kind == "class"
        for model_symbol in model.symbols
        if model_symbol.id == scope.owner_symbol_id
    }

    expected = {
        classes[scope_id]: symbol.id
        for scope_id, symbol in methods.items()
    }

    assert len(method_references) == 2
    assert method_references[0].symbol_id == expected["FirstClass"]
    assert method_references[1].symbol_id == expected["SecondClass"]


def test_collect_references_leaves_ambiguous_methods_unresolved(parse):
    text = """\
::class BuildConfig
::method shared
  return 1
::method shared
  return 2

config = .BuildConfig~new()
config~shared()
"""
    references = collect_references(parse(text), text)

    method_references = [
        reference
        for reference in references
        if reference.role == "method_selector"
        and reference.range.start_point[0] == 6
    ]

    assert len(method_references) == 1
    assert method_references[0].symbol_id is None


def test_build_semantic_model_handles_unicode_before_declaration(parse):
    text = "/* café */\n::class Account\n"
    model = build_semantic_model(parse(text), text)

    assert len(model.symbols) == 1
    assert model.symbols[0].name == "Account"


def test_collect_references_scopes_receiver_class_inference(parse):
    text = """\
::class FirstClass
::method shared
  return 1

::class SecondClass
::method shared
  return 2

::routine firstCaller
  item = .FirstClass~new()
  item~shared()

::routine secondCaller
  item = .SecondClass~new()
  item~shared()
"""
    model = build_semantic_model(parse(text), text)
    references = collect_references(parse(text), text)

    method_references = [
        reference
        for reference in references
        if reference.role == "method_selector"
        and reference.range.start_point[0] in (10, 14)
    ]

    methods_by_class = {
        next(
            symbol.name
            for symbol in model.symbols
            if symbol.id == scope.owner_symbol_id
        ): next(
            symbol
            for symbol in model.symbols
            if symbol.kind == "method" and symbol.scope_id == scope.id
        )
        for scope in model.scopes
        if scope.kind == "class"
    }

    assert len(method_references) == 2
    assert method_references[0].symbol_id == methods_by_class["FirstClass"].id
    assert method_references[1].symbol_id == methods_by_class["SecondClass"].id
