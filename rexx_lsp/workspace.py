# SPDX-License-Identifier: GPL-3.0-or-later
"""Workspace root detection and Rexx source-file discovery."""

from __future__ import annotations

import os
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from tree_sitter import Parser, Tree
from urllib.parse import urlparse
from urllib.request import url2pathname

from rexx_lsp.semantic import (
    Reference,
    SemanticModel,
    SourceRange,
    Symbol,
    build_semantic_model,
    collect_references,
    directive_name,
)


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

@dataclass(frozen=True)
class PackageDependency:
    """A package or library required by a source document."""

    name: str
    kind: str
    namespace: str | None
    source_range: SourceRange


@dataclass(frozen=True)
class WorkspaceSource:
    """A source file and its declared package dependencies."""

    uri: str
    dependencies: tuple[PackageDependency, ...]


def extract_package_dependencies(
    tree: Tree,
    text: str,
) -> tuple[PackageDependency, ...]:
    """Extract package dependencies declared by ::REQUIRES directives."""
    dependencies: list[PackageDependency] = []

    for node in tree.root_node.named_children:
        if node.type != "requires_directive":
            continue

        name = directive_name(node, text)
        if name is None:
            continue

        kind = "package"
        namespace = None

        for index, child in enumerate(node.children):
            if child.type == "LIBRARY":
                kind = "library"
                break

            if child.type == "NAMESPACE":
                kind = "package"
                namespace_node = next(
                    (
                        candidate
                        for candidate in node.children[index + 1:]
                        if candidate.is_named
                    ),
                    None,
                )
                if namespace_node is not None:
                    namespace = namespace_node.text.decode("utf-8")
                break

        dependencies.append(
            PackageDependency(
                name=name,
                kind=kind,
                namespace=namespace,
                source_range=SourceRange(
                    start_byte=node.start_byte,
                    end_byte=node.end_byte,
                    start_point=(
                        node.start_point.row,
                        node.start_point.column,
                    ),
                    end_point=(
                        node.end_point.row,
                        node.end_point.column,
                    ),
                ),
            )
        )

    return tuple(dependencies)


@dataclass(frozen=True)
class IndexedDocument:
    """Semantic snapshot of one indexed source document."""

    tree: Tree
    text: str
    model: SemanticModel
    references: tuple[Reference, ...]
    dependencies: tuple[PackageDependency, ...]


@dataclass(frozen=True)
class WorkspaceSymbol:
    """A declaration identified within its source document."""

    uri: str
    symbol: Symbol
    owner_class: str | None = None


@dataclass(frozen=True)
class ResolutionResult:
    """Outcome of resolving a reference within a workspace."""

    status: str
    name: str
    candidates: tuple[WorkspaceSymbol, ...] = ()


@dataclass
class WorkspaceIndex:
    """Document-local semantic models indexed across a workspace."""

    _documents: dict[str, IndexedDocument] = field(default_factory=dict)
    external_routines: set[str] = field(default_factory=set)

    def update_document(
        self,
        uri: str,
        tree: Tree,
        text: str,
    ) -> None:
        """Build and atomically replace the indexed snapshot for URI."""
        model = build_semantic_model(tree, text)
        references = collect_references(tree, text)
        dependencies = extract_package_dependencies(tree, text)

        self._documents[uri] = IndexedDocument(
            tree=tree,
            text=text,
            model=model,
            references=references,
            dependencies=dependencies,
        )

    def remove_document(self, uri: str) -> None:
        """Remove all indexed information belonging to URI."""
        self._documents.pop(uri, None)

    def get_document(self, uri: str) -> IndexedDocument | None:
        """Return the indexed snapshot for URI, if present."""
        return self._documents.get(uri)

    def iter_documents(self) -> tuple[tuple[str, IndexedDocument], ...]:
        """Return a snapshot of all indexed documents."""
        return tuple(self._documents.items())

    def source_inventory(self) -> tuple[WorkspaceSource, ...]:
        """Return all indexed sources and their package dependencies."""
        return tuple(
            WorkspaceSource(uri=uri, dependencies=document.dependencies)
            for uri, document in sorted(self._documents.items())
        )

    def iter_symbols(self) -> tuple[WorkspaceSymbol, ...]:
        """Return all declarations indexed across the workspace."""
        matches: list[WorkspaceSymbol] = []

        for uri, document in self._documents.items():
            symbols_by_id = {
                symbol.id: symbol
                for symbol in document.model.symbols
            }
            scopes_by_id = {
                scope.id: scope
                for scope in document.model.scopes
            }

            for symbol in document.model.symbols:
                scope = scopes_by_id[symbol.scope_id]
                owner_class = None

                if (
                    scope.kind == "class"
                    and scope.owner_symbol_id is not None
                ):
                    owner = symbols_by_id.get(scope.owner_symbol_id)
                    if owner is not None:
                        owner_class = owner.name

                matches.append(
                    WorkspaceSymbol(
                        uri=uri,
                        symbol=symbol,
                        owner_class=owner_class,
                    )
                )

        return tuple(sorted(
            matches,
            key=lambda item: (
                item.uri,
                item.symbol.declaration.start_byte,
            ),
        ))

    def refresh_files(
        self,
        files: Iterable[str | Path],
        parser: Parser,
    ) -> None:
        """Rebuild the index from the supplied disk-backed source files.

        Files that cannot be read are skipped. The existing index is
        replaced only after all readable files have been processed.
        """
        documents: dict[str, IndexedDocument] = {}

        for file_path in sorted({_normalise(path) for path in files}):
            try:
                text = file_path.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                continue

            tree = parser.parse(text.encode("utf-8"))
            model = build_semantic_model(tree, text)
            references = collect_references(tree, text)
            dependencies = extract_package_dependencies(tree, text)

            documents[file_path.as_uri()] = IndexedDocument(
                tree=tree,
                text=text,
                model=model,
                references=references,
                dependencies=dependencies,
            )

        self._documents = documents

    def lookup(
        self,
        name: str,
        *,
        kind: str | None = None,
        owner_class: str | None = None,
    ) -> tuple[WorkspaceSymbol, ...]:
        """Find declarations by name, optionally restricting their kind.

        Matching is case-insensitive. All candidates are returned so callers
        can distinguish unresolved, unique, and ambiguous results.
        """
        wanted_name = name.casefold()
        wanted_kind = kind.casefold() if kind is not None else None
        wanted_owner = (
            owner_class.casefold()
            if owner_class is not None
            else None
        )

        matches: list[WorkspaceSymbol] = []

        for uri, document in self._documents.items():
            model = document.model

            symbols_by_id = {
                symbol.id: symbol
                for symbol in model.symbols
            }
            scopes_by_id = {
                scope.id: scope
                for scope in model.scopes
            }

            for symbol in model.symbols:
                if symbol.name.casefold() != wanted_name:
                    continue

                if (
                    wanted_kind is not None
                    and symbol.kind.casefold() != wanted_kind
                ):
                    continue

                scope = scopes_by_id[symbol.scope_id]
                owning_class = None

                if (
                    scope.kind == "class"
                    and scope.owner_symbol_id is not None
                ):
                    owner = symbols_by_id.get(scope.owner_symbol_id)
                    if owner is not None:
                        owning_class = owner.name

                if wanted_owner is not None:
                    if (
                        owning_class is None
                        or owning_class.casefold() != wanted_owner
                    ):
                        continue

                matches.append(
                    WorkspaceSymbol(
                        uri=uri,
                        symbol=symbol,
                        owner_class=owning_class,
                    )
                )

        return tuple(sorted(
            matches,
            key=lambda item: (
                item.uri,
                item.symbol.declaration.start_byte,
            ),
        ))


    def resolve_reference(
        self,
        uri: str,
        reference: Reference,
    ) -> ResolutionResult:
        """Resolve a reference locally or against workspace declarations.

        Local declarations take precedence over declarations in other
        documents. Only routine calls and class references are currently
        resolved across documents.
        """
        document = self.get_document(uri)
        if document is None:
            return ResolutionResult("unresolved", "")

        source = document.text.encode("utf-8")
        name = source[
            reference.range.start_byte:reference.range.end_byte
        ].decode("utf-8")

        if not name:
            return ResolutionResult("unresolved", name)

        kinds = {
            "routine_call": "routine",
            "class_reference": "class",
        }
        kind = kinds.get(reference.role)

        # References with a local symbol identity are already resolved.
        if reference.symbol_id is not None:
            symbol = next(
                (
                    symbol
                    for symbol in document.model.symbols
                    if symbol.id == reference.symbol_id
                ),
                None,
            )
            if symbol is not None:
                candidate = WorkspaceSymbol(uri, symbol)
                return ResolutionResult(
                    "local",
                    name,
                    (candidate,),
                )

        # Do not infer cross-document label or method resolution without
        # the additional scope/receiver information those operations need.
        if kind is None:
            return ResolutionResult("unresolved", name)

        # Check declarations in the current document first, including
        # ambiguous declarations that collect_references() leaves unresolved.
        local_matches = tuple(
            WorkspaceSymbol(uri, symbol)
            for symbol in document.model.symbols
            if (
                symbol.name.casefold() == name.casefold()
                and symbol.kind == kind
            )
        )

        if len(local_matches) == 1:
            return ResolutionResult("local", name, local_matches)

        if len(local_matches) > 1:
            return ResolutionResult("ambiguous", name, local_matches)

        workspace_matches = tuple(
            candidate
            for candidate in self.lookup(name, kind=kind)
            if candidate.uri != uri
        )

        if len(workspace_matches) == 1:
            return ResolutionResult(
                "workspace",
                name,
                workspace_matches,
            )

        if len(workspace_matches) > 1:
            return ResolutionResult(
                "ambiguous",
                name,
                workspace_matches,
            )

        # External classification is explicit, never inferred from absence.
        if (
            kind == "routine"
            and name.casefold()
            in {item.casefold() for item in self.external_routines}
        ):
            return ResolutionResult("external", name)

        return ResolutionResult("unresolved", name)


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
