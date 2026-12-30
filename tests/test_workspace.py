# SPDX-License-Identifier: GPL-3.0-or-later
"""Workspace root detection and Rexx source-file discovery."""

from __future__ import annotations

from pathlib import Path

import pytest

from rexx_lsp.workspace import (
    WorkspaceState,
    discover_source_files,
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
