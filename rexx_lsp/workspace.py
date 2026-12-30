# SPDX-License-Identifier: GPL-3.0-or-later
"""Workspace root detection and Rexx source-file discovery."""

from __future__ import annotations

import os
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import url2pathname


PROJECT_MARKERS = (
    ".git",
    ".hg",
    ".svn",
    "Makefile",
    "makefile",
    "GNUmakefile",
    ".projectile",
)

SOURCE_SUFFIXES = frozenset({
    ".rex",
    ".rexx",
    ".rx",
    ".orx",
    ".cls",
})

DEFAULT_EXCLUDED_DIRS = frozenset({
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    "env",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".tox",
    "build",
    "dist",
})

def file_uri_path(uri: str) -> Path | None:
    """Convert a local file URI to a filesystem path."""
    parsed = urlparse(uri)
    if parsed.scheme != "file":
        return None

    path = url2pathname(parsed.path)
    if parsed.netloc and parsed.netloc != "localhost":
        path = f"//{parsed.netloc}{path}"

    return Path(path).resolve()


@dataclass
class WorkspaceState:
    """Filesystem inventory for the currently selected workspace folders."""

    roots: tuple[Path, ...] = field(default_factory=tuple)
    files: tuple[Path, ...] = field(default_factory=tuple)

    def refresh(self, folders: Iterable[str | Path]) -> None:
        """Rebuild project roots and source-file inventory."""
        # Use an explicit loop, it is clearer and avoids repeated
        # filesystem resolution
        base_roots = set()
        for folder in folders:
            path = _normalise(folder)
            if path.is_dir():
                base_roots.add(path)

        roots = set(base_roots)
        for root in base_roots:
            roots.update(find_project_roots(root))

        self.roots = tuple(sorted(roots))
        self.files = discover_source_files(tuple(sorted(base_roots)))


def _normalise(path: str | Path) -> Path:
    """Return an absolute, normalised path without requiring it to exist."""
    return Path(path).expanduser().resolve()


def is_project_root(path: str | Path) -> bool:
    """Return whether PATH contains a recognised project marker."""
    directory = _normalise(path)
    if not directory.is_dir():
        return False

    return any((directory / marker).exists() for marker in PROJECT_MARKERS)


def find_project_roots(
    directory: str | Path,
    *,
    excluded_dirs: Iterable[str] = DEFAULT_EXCLUDED_DIRS,
) -> tuple[Path, ...]:
    """Find all recognised project roots below DIRECTORY, including it.

    Nested projects are retained.  Symlinked directories are not traversed.
    The returned paths are absolute and sorted.
    """
    root = _normalise(directory)
    if not root.is_dir():
        return ()

    excluded = frozenset(excluded_dirs)
    found: list[Path] = []

    for current, dirnames, _filenames in os.walk(
        root,
        topdown=True,
        followlinks=False,
    ):
        current_path = Path(current)

        # Do not descend into generated directories or VCS metadata.
        dirnames[:] = sorted(
            name
            for name in dirnames
            if name not in excluded
            and not (current_path / name).is_symlink()
        )

        if is_project_root(current_path):
            found.append(current_path)

    return tuple(sorted(set(found)))


def infer_workspace_root(file_path: str | Path) -> Path:
    """Infer a workspace root from an opened file path.

    The nearest ancestor containing a recognised project marker wins.
    If no marker is found, return the file's parent directory.
    A directory argument is treated as the starting directory itself.
    """
    path = _normalise(file_path)
    start = path if path.is_dir() else path.parent

    for directory in (start, *start.parents):
        if is_project_root(directory):
            return directory

    return start


def discover_source_files(
    roots: str | Path | Iterable[str | Path],
    *,
    extensions: Iterable[str] = SOURCE_SUFFIXES,
    excluded_dirs: Iterable[str] = DEFAULT_EXCLUDED_DIRS,
) -> tuple[Path, ...]:
    """Discover Rexx source files beneath one or more workspace roots.

    Extensions are matched case-insensitively and should include the leading
    dot. Overlapping roots do not produce duplicate results.

    Symlinked directories and symlinked files are ignored so discovery does
    not accidentally escape the selected workspace boundaries.
    """
    if isinstance(roots, (str, Path)):
        root_values = (roots,)
    else:
        root_values = tuple(roots)

    normalised_roots = tuple(sorted({
        _normalise(root)
        for root in root_values
        if _normalise(root).is_dir()
    }))

    suffixes = frozenset(
        suffix.lower() if suffix.startswith(".") else f".{suffix.lower()}"
        for suffix in extensions
    )
    excluded = frozenset(excluded_dirs)
    found: set[Path] = set()

    for root in normalised_roots:
        for current, dirnames, filenames in os.walk(
            root,
            topdown=True,
            followlinks=False,
        ):
            current_path = Path(current)

            dirnames[:] = sorted(
                name
                for name in dirnames
                if name not in excluded
                and not (current_path / name).is_symlink()
            )

            for filename in filenames:
                candidate = current_path / filename

                if candidate.is_symlink():
                    continue
                if candidate.suffix.lower() not in suffixes:
                    continue
                if candidate.is_file():
                    found.add(candidate)

    return tuple(sorted(found))
