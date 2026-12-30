# SPDX-License-Identifier: GPL-3.0-or-later
"""Workspace root detection and Rexx source-file discovery."""

from __future__ import annotations

from pathlib import Path
from tree_sitter import Parser

import pytest

from rexx_lsp.grammar import load_language
from rexx_lsp.semantic import (
    Scope,
    SemanticModel,
    SourceRange,
    Symbol,
)
from rexx_lsp.workspace import (
    WorkspaceState,
    WorkspaceIndex,
    discover_source_files,
    extract_package_dependencies,
    file_uri_path,
    find_project_roots,
    infer_workspace_root,
    is_project_root,
)


@pytest.mark.parametrize(
    "marker",
    [
        ".git",
        ".hg",
        ".svn",
        "Makefile",
        "makefile",
        "GNUmakefile",
        ".projectile",
    ],
)
def test_recognises_project_markers(tmp_path, marker):
    root = tmp_path / "project"
    root.mkdir()

    marker_path = root / marker
    if marker == ".git":
        # Git worktrees and submodules can use a .git file.
        marker_path.write_text("gitdir: ../.git/worktrees/example\n")
    else:
        marker_path.touch()

    assert is_project_root(root)


def test_non_project_directory_is_not_a_root(tmp_path):
    assert not is_project_root(tmp_path)


def test_finds_project_root_in_tree(tmp_path):
    root = tmp_path / "project"
    nested = root / "src"
    nested.mkdir(parents=True)
    (root / "Makefile").touch()

    assert find_project_roots(tmp_path) == (root.resolve(),)


def test_finds_nested_project_roots(tmp_path):
    outer = tmp_path / "outer"
    inner = outer / "vendor" / "inner"
    inner.mkdir(parents=True)

    (outer / ".git").mkdir()
    (inner / ".hg").mkdir()

    assert find_project_roots(tmp_path) == (
        outer.resolve(),
        inner.resolve(),
    )


def test_infers_nearest_ancestor_root(tmp_path):
    outer = tmp_path / "outer"
    inner = outer / "nested"
    source_dir = inner / "src"
    source_dir.mkdir(parents=True)

    (outer / ".git").mkdir()
    (inner / "Makefile").touch()

    source = source_dir / "example.rexx"
    source.touch()

    assert infer_workspace_root(source) == inner.resolve()


def test_infers_root_from_directory_argument(tmp_path):
    root = tmp_path / "project"
    source_dir = root / "src"
    source_dir.mkdir(parents=True)
    (root / ".projectile").touch()

    assert infer_workspace_root(source_dir) == root.resolve()


def test_falls_back_to_file_parent_without_marker(tmp_path):
    source_dir = tmp_path / "project" / "src"
    source_dir.mkdir(parents=True)
    source = source_dir / "example.rexx"

    assert infer_workspace_root(source) == source_dir.resolve()


@pytest.mark.parametrize(
    "filename",
    [
        "main.rex",
        "module.rexx",
        "utility.rx",
        "application.orx",
        "Account.cls",
        "UPPER.REXX",
        "MIXED.OrX",
    ],
)
def test_discovers_supported_source_extensions(tmp_path, filename):
    root = tmp_path / "project"
    root.mkdir()
    source = root / filename
    source.touch()

    assert discover_source_files(root) == (source.resolve(),)


def test_ignores_non_source_files(tmp_path):
    root = tmp_path / "project"
    root.mkdir()

    for filename in ("README.md", "Makefile", "notes.txt", "module.py"):
        (root / filename).touch()

    assert discover_source_files(root) == ()


def test_excludes_generated_and_metadata_directories(tmp_path):
    root = tmp_path / "project"
    root.mkdir()

    (root / "main.rexx").touch()

    for dirname in (".git", ".venv", "build", "dist", "node_modules"):
        directory = root / dirname
        directory.mkdir()
        (directory / "ignored.rexx").touch()

    assert discover_source_files(root) == (
        (root / "main.rexx").resolve(),
    )


def test_discovers_sources_recursively(tmp_path):
    root = tmp_path / "project"
    nested = root / "src" / "lib"
    nested.mkdir(parents=True)

    first = root / "main.rexx"
    second = nested / "helper.rx"
    first.touch()
    second.touch()

    assert discover_source_files(root) == (
        first.resolve(),
        second.resolve(),
    )


def test_overlapping_roots_do_not_duplicate_files(tmp_path):
    root = tmp_path / "project"
    nested = root / "src"
    nested.mkdir(parents=True)

    source = nested / "main.rexx"
    source.touch()

    assert discover_source_files((root, nested)) == (
        source.resolve(),
    )


def test_multiple_roots_are_supported(tmp_path):
    first_root = tmp_path / "first"
    second_root = tmp_path / "second"
    first_root.mkdir()
    second_root.mkdir()

    first = first_root / "one.rexx"
    second = second_root / "two.rex"
    first.touch()
    second.touch()

    assert discover_source_files((first_root, second_root)) == (
        first.resolve(),
        second.resolve(),
    )


def test_custom_extensions_can_be_supplied(tmp_path):
    root = tmp_path / "project"
    root.mkdir()

    source = root / "script.custom"
    source.touch()

    assert discover_source_files(root, extensions={".custom"}) == (
        source.resolve(),
    )


def test_custom_excluded_directories_can_be_supplied(tmp_path):
    root = tmp_path / "project"
    ignored = root / "generated"
    ignored.mkdir(parents=True)

    source = ignored / "generated.rexx"
    source.touch()

    assert discover_source_files(
        root,
        excluded_dirs={"generated"},
    ) == ()


def test_does_not_follow_symlinked_directories(tmp_path):
    root = tmp_path / "project"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()

    source = outside / "outside.rexx"
    source.touch()

    link = root / "linked"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("directory symlinks are unavailable")

    assert discover_source_files(root) == ()


def test_does_not_include_symlinked_source_files(tmp_path):
    root = tmp_path / "project"
    outside = tmp_path / "outside.rexx"
    root.mkdir()
    outside.touch()

    link = root / "linked.rexx"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("file symlinks are unavailable")

    assert discover_source_files(root) == ()


def test_workspace_state_empty():
    state = WorkspaceState()

    state.refresh([])

    assert state.roots == ()
    assert state.files == ()


def test_workspace_state_keeps_explicit_root_without_marker(tmp_path):
    source = tmp_path / "main.rex"
    source.write_text("say 'hello'\n")

    state = WorkspaceState()
    state.refresh([tmp_path])

    assert state.roots == (tmp_path.resolve(),)
    assert state.files == (source.resolve(),)


def test_workspace_state_discovers_nested_projects(tmp_path):
    nested = tmp_path / "nested"
    nested.mkdir()
    (nested / ".git").mkdir()

    state = WorkspaceState()
    state.refresh([tmp_path])

    assert tmp_path.resolve() in state.roots
    assert nested.resolve() in state.roots


def test_workspace_state_refresh_removes_old_files(tmp_path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()

    first_file = first / "one.rex"
    second_file = second / "two.rex"
    first_file.write_text("say 'one'\n")
    second_file.write_text("say 'two'\n")

    state = WorkspaceState()
    state.refresh([first, second])
    assert first_file.resolve() in state.files
    assert second_file.resolve() in state.files

    state.refresh([second])

    assert first_file.resolve() not in state.files
    assert second_file.resolve() in state.files


def test_file_uri_path_round_trip(tmp_path):
    source = tmp_path / "file with spaces.rex"
    source.write_text("say 'hello'\n")

    assert file_uri_path(source.as_uri()) == source.resolve()


def test_file_uri_path_decodes_once(tmp_path):
    source = tmp_path / "file%20name.rex"
    source.write_text("say 'hello'\n")

    assert file_uri_path(source.as_uri()) == source.resolve()


def test_file_uri_path_rejects_non_file_uri():
    assert file_uri_path("https://example.com/sample.rex") is None


def test_workspace_index_lookup_is_case_insensitive(parse):
    index = WorkspaceIndex()
    text = "::class Customer\n"

    index.update_document(
        "file:///project/customer.cls",
        parse(text),
        text,
    )

    result = index.lookup("CUSTOMER", kind="CLASS")

    assert len(result) == 1
    assert result[0].uri == "file:///project/customer.cls"
    assert result[0].symbol.name == "Customer"

    document = index.get_document("file:///project/customer.cls")
    assert document is not None
    assert document.text == text
    assert document.tree.root_node.type == "program"
    assert not document.tree.root_node.has_error

def test_workspace_index_returns_all_duplicate_declarations(parse):
    index = WorkspaceIndex()

    first_text = "::routine Calculate\nreturn 1\n"
    second_text = "::routine calculate\nreturn 2\n"

    index.update_document(
        "file:///project/first.rex",
        parse(first_text),
        first_text,
    )
    index.update_document(
        "file:///project/second.rex",
        parse(second_text),
        second_text,
    )

    result = index.lookup("CALCULATE", kind="routine")

    assert len(result) == 2
    assert {item.uri for item in result} == {
        "file:///project/first.rex",
        "file:///project/second.rex",
    }


def test_workspace_index_filters_by_kind(parse):
    index = WorkspaceIndex()

    text = """\
::routine Process
Process:
  return 1
"""

    index.update_document(
        "file:///project/main.rex",
        parse(text),
        text,
    )

    assert len(index.lookup("Process")) == 2
    assert len(index.lookup("Process", kind="routine")) == 1
    assert len(index.lookup("Process", kind="label")) == 1
    assert index.lookup("Process", kind="class") == ()


def test_workspace_index_preserves_document_local_symbol_identity(parse):
    index = WorkspaceIndex()

    text = "::routine Shared\nreturn 1\n"

    index.update_document(
        "file:///project/first.rex",
        parse(text),
        text,
    )
    index.update_document(
        "file:///project/second.rex",
        parse(text),
        text,
    )

    result = index.lookup("Shared", kind="routine")

    assert len(result) == 2
    assert result[0].symbol.id == result[1].symbol.id
    assert result[0].uri != result[1].uri


def test_workspace_index_replacing_document_removes_old_declarations(parse):
    index = WorkspaceIndex()

    uri = "file:///project/main.rex"

    old_text = "::routine OldName\nreturn 1\n"
    new_text = "::routine NewName\nreturn 2\n"

    index.update_document(uri, parse(old_text), old_text)
    index.update_document(uri, parse(new_text), new_text)

    assert index.lookup("OldName") == ()
    assert len(index.lookup("NewName")) == 1

    document = index.get_document(uri)
    assert document is not None
    assert document.text == new_text


def test_workspace_index_removing_document_removes_declarations(parse):
    index = WorkspaceIndex()
    uri = "file:///project/main.rex"

    text = "::routine Calculate\nreturn 1\n"
    index.update_document(uri, parse(text), text)

    index.remove_document(uri)

    assert index.lookup("Calculate") == ()
    assert index.get_document(uri) is None


def test_workspace_index_remove_unknown_document_is_harmless():
    index = WorkspaceIndex()

    index.remove_document("file:///project/missing.rex")

    assert index.lookup("Anything") == ()


def test_workspace_index_lookup_includes_owning_class(parse):
    index = WorkspaceIndex()

    text = """\
::class "Customer" public
::method Save
  return 1
"""

    index.update_document(
        "file:///project/customer.cls",
        parse(text),
        text,
    )

    result = index.lookup("save", kind="method")

    assert len(result) == 1
    assert result[0].owner_class == "Customer"

    assert len(
        index.lookup("Save", kind="method", owner_class="CUSTOMER")
    ) == 1

    assert index.lookup(
        "Save", kind="method", owner_class="Account"
    ) == ()


def test_workspace_index_refresh_files_indexes_disk_documents(
    tmp_path, parse
):
    from tree_sitter import Parser
    from rexx_lsp.grammar import load_language

    first = tmp_path / "first.rex"
    second = tmp_path / "second.cls"

    first.write_text("::routine Calculate\nreturn 1\n", encoding="utf-8")
    second.write_text("::class Customer\n", encoding="utf-8")

    index = WorkspaceIndex()
    parser = Parser(load_language())

    index.refresh_files([first, second], parser)

    assert len(index.lookup("Calculate", kind="routine")) == 1
    assert len(index.lookup("Customer", kind="class")) == 1
    assert index.get_document(first.as_uri()) is not None
    assert index.get_document(second.as_uri()) is not None


def test_workspace_index_refresh_files_removes_stale_documents(
    tmp_path, parse
):
    from tree_sitter import Parser
    from rexx_lsp.grammar import load_language

    first = tmp_path / "first.rex"
    second = tmp_path / "second.rex"

    first.write_text("::routine First\nreturn 1\n", encoding="utf-8")
    second.write_text("::routine Second\nreturn 2\n", encoding="utf-8")

    index = WorkspaceIndex()
    parser = Parser(load_language())

    index.refresh_files([first, second], parser)
    index.refresh_files([second], parser)

    assert index.lookup("First") == ()
    assert len(index.lookup("Second")) == 1
    assert index.get_document(first.as_uri()) is None


def test_workspace_index_refresh_files_skips_unreadable_files(
    tmp_path,
):
    from tree_sitter import Parser
    from rexx_lsp.grammar import load_language

    valid = tmp_path / "valid.rex"
    invalid = tmp_path / "invalid.rex"

    valid.write_text("::routine Valid\nreturn 1\n", encoding="utf-8")
    invalid.write_bytes(b"\xff\xfe")

    index = WorkspaceIndex()
    parser = Parser(load_language())

    index.refresh_files([valid, invalid], parser)

    assert len(index.lookup("Valid")) == 1
    assert index.get_document(invalid.as_uri()) is None


def test_workspace_index_open_buffer_overrides_disk(tmp_path, parse):
    from tree_sitter import Parser
    from rexx_lsp.grammar import load_language

    path = tmp_path / "main.rex"
    disk_text = "::routine SavedVersion\nreturn 1\n"
    buffer_text = "::routine UnsavedVersion\nreturn 2\n"

    path.write_text(disk_text, encoding="utf-8")

    index = WorkspaceIndex()
    parser = Parser(load_language())
    index.refresh_files([path], parser)

    index.update_document(
        path.as_uri(),
        parse(buffer_text),
        buffer_text,
    )

    assert index.lookup("SavedVersion") == ()
    assert len(index.lookup("UnsavedVersion", kind="routine")) == 1

    document = index.get_document(path.as_uri())
    assert document is not None
    assert document.text == buffer_text


def test_workspace_index_restores_disk_version_after_close(tmp_path, parse):
    from tree_sitter import Parser
    from rexx_lsp.grammar import load_language

    path = tmp_path / "main.rex"
    disk_text = "::routine SavedVersion\nreturn 1\n"
    buffer_text = "::routine UnsavedVersion\nreturn 2\n"

    path.write_text(disk_text, encoding="utf-8")

    index = WorkspaceIndex()
    parser = Parser(load_language())
    index.refresh_files([path], parser)

    # Opening and editing the document replaces its disk snapshot.
    index.update_document(
        path.as_uri(),
        parse(buffer_text),
        buffer_text,
    )

    # Closing restores the contents currently saved on disk.
    restored_text = path.read_text(encoding="utf-8")
    index.update_document(
        path.as_uri(),
        parse(restored_text),
        restored_text,
    )

    assert index.lookup("UnsavedVersion") == ()
    assert len(index.lookup("SavedVersion", kind="routine")) == 1

    document = index.get_document(path.as_uri())
    assert document is not None
    assert document.text == disk_text


def test_workspace_index_resolves_routine_in_another_document(
    tmp_path, parse
):
    declaration_uri = (tmp_path / "library.rex").as_uri()
    caller_uri = (tmp_path / "main.rex").as_uri()

    declaration_text = "::routine Helper\nreturn 1\n"
    caller_text = "::routine Main\ncall helper\n"

    index = WorkspaceIndex()
    index.update_document(
        declaration_uri,
        parse(declaration_text),
        declaration_text,
    )
    index.update_document(
        caller_uri,
        parse(caller_text),
        caller_text,
    )

    reference = index.get_document(caller_uri).references[0]
    result = index.resolve_reference(caller_uri, reference)

    assert result.status == "workspace"
    assert result.name == "helper"
    assert len(result.candidates) == 1
    assert result.candidates[0].uri == declaration_uri


def test_workspace_index_resolves_class_in_another_document(
    tmp_path, parse
):
    declaration_uri = (tmp_path / "classes.rex").as_uri()
    caller_uri = (tmp_path / "main.rex").as_uri()

    declaration_text = "::class BuildConfig\n"
    caller_text = "::routine Main\nconfig = .BuildConfig~new()\n"

    index = WorkspaceIndex()
    index.update_document(
        declaration_uri,
        parse(declaration_text),
        declaration_text,
    )
    index.update_document(
        caller_uri,
        parse(caller_text),
        caller_text,
    )

    reference = next(
        ref for ref in index.get_document(caller_uri).references
        if ref.role == "class_reference"
    )
    result = index.resolve_reference(caller_uri, reference)

    assert result.status == "workspace"
    assert result.name == "BuildConfig"
    assert result.candidates[0].uri == declaration_uri


def test_workspace_index_prefers_local_routine(
    tmp_path, parse
):
    local_uri = (tmp_path / "main.rex").as_uri()
    other_uri = (tmp_path / "library.rex").as_uri()

    local_text = "::routine Helper\nreturn 1\n::routine Main\ncall helper\n"
    other_text = "::routine Helper\nreturn 2\n"

    index = WorkspaceIndex()
    index.update_document(local_uri, parse(local_text), local_text)
    index.update_document(other_uri, parse(other_text), other_text)

    reference = next(
        ref for ref in index.get_document(local_uri).references
        if ref.role == "routine_call"
    )
    result = index.resolve_reference(local_uri, reference)

    assert result.status == "local"
    assert result.candidates[0].uri == local_uri


def test_workspace_index_reports_ambiguous_workspace_routines(
    tmp_path, parse
):
    caller_uri = (tmp_path / "main.rex").as_uri()
    first_uri = (tmp_path / "first.rex").as_uri()
    second_uri = (tmp_path / "second.rex").as_uri()

    caller_text = "::routine Main\ncall Helper\n"
    declaration_text = "::routine Helper\nreturn 1\n"

    index = WorkspaceIndex()
    index.update_document(caller_uri, parse(caller_text), caller_text)
    index.update_document(first_uri, parse(declaration_text), declaration_text)
    index.update_document(second_uri, parse(declaration_text), declaration_text)

    reference = index.get_document(caller_uri).references[0]
    result = index.resolve_reference(caller_uri, reference)

    assert result.status == "ambiguous"
    assert len(result.candidates) == 2


def test_workspace_index_leaves_unknown_routine_unresolved(
    tmp_path, parse
):
    uri = (tmp_path / "main.rex").as_uri()
    text = "::routine Main\ncall Missing\n"

    index = WorkspaceIndex()
    index.update_document(uri, parse(text), text)

    result = index.resolve_reference(
        uri,
        index.get_document(uri).references[0],
    )

    assert result.status == "unresolved"
    assert result.name == "Missing"


def test_workspace_index_classifies_explicit_external_routine(
    tmp_path, parse
):
    uri = (tmp_path / "main.rex").as_uri()
    text = "::routine Main\ncall ExternalHelper\n"

    index = WorkspaceIndex(
        external_routines={"externalhelper"},
    )
    index.update_document(uri, parse(text), text)

    result = index.resolve_reference(
        uri,
        index.get_document(uri).references[0],
    )

    assert result.status == "external"


def test_workspace_index_prefers_workspace_routine_over_external(parse):
    index = WorkspaceIndex()
    library_text = "::routine shared\n  return 1\n"
    caller_text = "::routine caller\n  call shared\n"

    index.update_document(
        "file:///project/library.rexx",
        parse(library_text),
        library_text,
    )
    index.update_document(
        "file:///project/caller.rexx",
        parse(caller_text),
        caller_text,
    )
    index.external_routines.add("SHARED")

    caller = index.get_document("file:///project/caller.rexx")
    reference = next(
        ref for ref in caller.references
        if ref.role == "routine_call"
    )

    result = index.resolve_reference(
        "file:///project/caller.rexx",
        reference,
    )

    assert result.status == "workspace"
    assert len(result.candidates) == 1
    assert result.candidates[0].uri == "file:///project/library.rexx"


def test_workspace_index_iter_symbols(parse):
    index = WorkspaceIndex()

    library_uri = "file:///project/library.rexx"
    library_text = (
        "::class Account\n"
        "::method calculate\n"
        "::routine helper\n"
    )

    index.update_document(
        library_uri,
        parse(library_text),
        library_text,
    )

    symbols = index.iter_symbols()

    assert [
        (item.symbol.name, item.symbol.kind, item.owner_class)
        for item in symbols
    ] == [
        ("Account", "class", None),
        ("calculate", "method", "Account"),
        ("helper", "routine", None),
    ]


def test_extract_package_dependencies(parse):
    text = (
        "::requires mypkg\n"
        "::requires mylib library\n"
        "::requires app namespace myns\n"
        '::requires "shared/common.rexx"\n'
        "::requires 'shared/utils.rexx'\n"
    )

    dependencies = extract_package_dependencies(parse(text), text)

    assert [
        (dependency.name, dependency.kind, dependency.namespace)
        for dependency in dependencies
    ] == [
        ("mypkg", "package", None),
        ("mylib", "library", None),
        ("app", "package", "myns"),
        ("shared/common.rexx", "package", None),
        ("shared/utils.rexx", "package", None),
    ]
    for dependency in dependencies:
        directive = text.encode("utf-8")[
            dependency.source_range.start_byte:
            dependency.source_range.end_byte
        ]
        assert directive.startswith(b"::requires")


def test_extract_package_dependencies_without_requires(parse):
    text = "say 'hello'\n"

    assert extract_package_dependencies(parse(text), text) == ()


def test_workspace_index_stores_package_dependencies(parse):
    text = "::requires mylib library\n"
    index = WorkspaceIndex()

    index.update_document("file:///project/main.rexx", parse(text), text)

    document = index.get_document("file:///project/main.rexx")
    assert document is not None
    assert [
        (item.name, item.kind, item.namespace)
        for item in document.dependencies
    ] == [("mylib", "library", None)]


def test_refresh_files_stores_package_dependencies(tmp_path, parse):
    source = tmp_path / "main.rexx"
    source.write_text(
        "::requires mylib library\n"
        "::requires other namespace myns\n",
        encoding="utf-8",
    )

    parser = Parser(load_language())
    index = WorkspaceIndex()

    index.refresh_files([source], parser)

    document = index.get_document(source.resolve().as_uri())
    assert document is not None
    assert [
        (item.name, item.kind, item.namespace)
        for item in document.dependencies
    ] == [
        ("mylib", "library", None),
        ("other", "package", "myns"),
    ]


def test_workspace_index_source_inventory(parse):
    index = WorkspaceIndex()

    second_uri = "file:///project/second.rexx"
    first_uri = "file:///project/first.rexx"

    index.update_document(
        second_uri,
        parse("::requires library LIBRARY\n"),
        "::requires library LIBRARY\n",
    )
    index.update_document(
        first_uri,
        parse("::requires common\n"),
        "::requires common\n",
    )

    inventory = index.source_inventory()

    assert [source.uri for source in inventory] == [
        first_uri,
        second_uri,
    ]

    assert [
        (dependency.name, dependency.kind)
        for dependency in inventory[0].dependencies
    ] == [("common", "package")]

    assert [
        (dependency.name, dependency.kind)
        for dependency in inventory[1].dependencies
    ] == [("library", "library")]

    index.remove_document(first_uri)

    assert [
        source.uri for source in index.source_inventory()
    ] == [second_uri]
