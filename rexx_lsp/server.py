# SPDX-License-Identifier: GPL-3.0-or-later
"""
server.py — pygls wiring for rexx-lsp.

The server keeps one parse tree per open document.  Diagnostics are
published on open/change/save; the optional Regina pass runs only on
save (it is two orders of magnitude slower than the incremental
tree-sitter parse, and it never fires for ooRexx files, which Regina
cannot parse anyway).
"""

from __future__ import annotations

import logging

from lsprotocol import types
from pygls.lsp.server import LanguageServer
from tree_sitter import Language, Parser, Tree

from rexx_lsp import(
    analysis,
    completion,
    formatting,
    hover,
    oorexx,
    regina,
    workspace,
)
from rexx_lsp.grammar import load_language

logger = logging.getLogger(__name__)

DIAG_SOURCE = "rexx-lsp"


class _DocState:
    """Parse tree + source snapshot for one open document."""

    __slots__ = ("tree", "text", "version")

    def __init__(
        self, tree: Tree, text: str, version: int | None = None
    ) -> None:
        self.tree = tree
        self.text = text
        self.version = version


def create_server(
    regina_check: bool = False,
    regina_path: str = "regina",
    language: Language | None = None,
    oorexx_check: bool = False,
    oorexx_path: str = "rexxc",
) -> LanguageServer:
    """Build the server instance (dependency-injected for tests)."""
    if language is None:
        language = load_language()
    parser = Parser(language)
    index_parser = Parser(language)
    workspace_index = workspace.WorkspaceIndex()

    state: dict[str, _DocState] = {}
    server = LanguageServer("rexx-lsp", __import__("rexx_lsp").__version__)

    workspace_state = workspace.WorkspaceState()

    def refresh_workspace_index() -> None:
        workspace_index.refresh_files(
            workspace_state.files,
            index_parser,
        )

        # Open documents take precedence over their disk versions.
        for uri, doc_state in state.items():
            path = workspace.file_uri_path(uri)
            if path is None:
                continue

            if any(path.is_relative_to(root) for root in workspace_state.roots):
                workspace_index.update_document(
                    uri,
                    doc_state.tree,
                    doc_state.text,
                )

    def is_workspace_source(uri: str) -> bool:
        path = workspace.file_uri_path(uri)
        if path is None:
            return False

        return (
            path.suffix.lower() in workspace.SOURCE_SUFFIXES
            and any(
                path.is_relative_to(root)
                for root in workspace_state.roots
            )
        )

    def update_open_document_index(
        uri: str,
        doc_state: _DocState,
    ) -> None:
        if is_workspace_source(uri):
            workspace_index.update_document(
                uri,
                doc_state.tree,
                doc_state.text,
            )

    def restore_disk_document(uri: str) -> None:
        if not is_workspace_source(uri):
            workspace_index.remove_document(uri)
            return

        path = workspace.file_uri_path(uri)
        if path is None:
            workspace_index.remove_document(uri)
            return

        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            workspace_index.remove_document(uri)
            return

        tree = index_parser.parse(text.encode("utf-8"))
        workspace_index.update_document(uri, tree, text)

    def reference_at(
        uri: str,
        text: str,
        point: tuple[int, int],
    ) -> workspace.Reference | None:
        """Find the indexed reference under a character position."""
        document = workspace_index.get_document(uri)
        if document is None:
            return None

        row, col = point
        lines = text.split("\n")

        if row < 0 or row >= len(lines):
            return None

        byte_col = len(lines[row][:col].encode("utf-8"))
        position = (row, byte_col)

        for reference in document.references:
            source_range = reference.range
            if (
                source_range.start_point
                <= position
                < source_range.end_point
            ):
                return reference

        return None

    def workspace_target_at(
        uri: str,
        st: _DocState,
        point: tuple[int, int],
    ) -> workspace.WorkspaceSymbol | None:
        """Return one unambiguous routine or class target at POINT."""
        symbol = analysis.symbol_at(st.tree, st.text, point)

        if symbol is not None:
            if symbol.kind not in {"routine", "class"}:
                return None
            return workspace.WorkspaceSymbol(uri, symbol)

        reference = reference_at(uri, st.text, point)
        if reference is None:
            return None

        result = workspace_index.resolve_reference(uri, reference)

        if (
            result.status not in {"local", "workspace"}
            or len(result.candidates) != 1
        ):
            return None

        return result.candidates[0]

    # ---------------------------------------------------------- helpers

    def parse_doc(ls: LanguageServer, uri: str) -> _DocState | None:
        doc = ls.workspace.get_text_document(uri)
        text = doc.source
        tree = parser.parse(text.encode("utf-8"))
        st = _DocState(tree, text, doc.version)
        state[uri] = st
        return st

    def publish(
        ls: LanguageServer,
        uri: str,
        diags: list,
        version: int | None = None,
    ) -> None:
        diags.sort(key=lambda d: (
            d.range.start.line,
            d.range.start.character,
            d.range.end.line,
            d.range.end.character,
            d.source or "",
            str(d.code or ""),
        ))
        ls.text_document_publish_diagnostics(
            types.PublishDiagnosticsParams(
                uri=uri, diagnostics=diags, version=version
            )
        )

    def publish_full(ls: LanguageServer, uri: str, st: _DocState) -> None:
        publish(
            ls, uri, analysis.collect_diagnostics(st.tree, st.text),
            version=st.version,
        )


    @server.feature(types.INITIALIZE)
    def initialize(ls: LanguageServer, params: types.InitializeParams):
        if params.workspace_folders is not None:
            folder_uris = [
                folder.uri for folder in params.workspace_folders
            ]
        elif ls.workspace.root_uri is not None:
            folder_uris = [ls.workspace.root_uri]
        elif ls.workspace.root_path is not None:
            workspace_state.refresh([ls.workspace.root_path])
            refresh_workspace_index()
            return
        else:
            folder_uris = []

        folders = (
            path
            for uri in folder_uris
            if (path := workspace.file_uri_path(uri)) is not None
        )
        workspace_state.refresh(folders)
        refresh_workspace_index()


    @server.feature(types.WORKSPACE_DID_CHANGE_WORKSPACE_FOLDERS)
    def did_change_workspace_folders(
        ls: LanguageServer,
        params: types.DidChangeWorkspaceFoldersParams,
    ):
        folders = (
            path
            for folder in ls.workspace.folders.values()
            if (path := workspace.file_uri_path(folder.uri)) is not None
        )
        workspace_state.refresh(folders)
        refresh_workspace_index()

    # ----------------------------------------------------- notifications

    @server.feature(types.TEXT_DOCUMENT_DID_OPEN)
    def did_open(ls: LanguageServer, params: types.DidOpenTextDocumentParams):
        uri = params.text_document.uri
        st = parse_doc(ls, uri)
        update_open_document_index(uri, st)
        publish_full(ls, uri, st)

    @server.feature(types.TEXT_DOCUMENT_DID_CHANGE)
    def did_change(
        ls: LanguageServer,
        params: types.DidChangeTextDocumentParams,
    ):
        uri = params.text_document.uri
        st = state.get(uri)

        if st is None:
            st = parse_doc(ls, uri)
        else:
            # pygls has already applied these changes to its workspace
            # document. Apply the same ordered changes to our previous
            # source snapshot and edit its Tree-sitter tree in parallel.
            text = st.text
            tree = st.tree

            try:
                tree, text = _parse_incrementally(
                    parser, tree, text, params.content_changes
                )

                doc = ls.workspace.get_text_document(uri)

                if text != doc.source:
                    raise ValueError(
                        "incremental edit result differs from pygls document"
                    )

                st = _DocState(
                    tree,
                    text,
                    params.text_document.version,
                )
                state[uri] = st

            except (AttributeError, IndexError, TypeError, ValueError):
                # Recover from invalid ranges or synchronization mismatches.
                logger.warning(
                    "Falling back to full parse for %s after edit mismatch",
                    uri,
                )
                st = parse_doc(ls, uri)

        update_open_document_index(uri, st)
        publish_full(ls, uri, st)

    @server.feature(types.TEXT_DOCUMENT_DID_SAVE)
    def did_save(ls: LanguageServer, params: types.DidSaveTextDocumentParams):
        uri = params.text_document.uri
        st = state.get(uri)
        doc = ls.workspace.get_text_document(uri)
        if st is None or st.text != doc.source:
            st = parse_doc(ls, uri)

        update_open_document_index(uri, st)

        diags = analysis.collect_diagnostics(st.tree, st.text)
        lines = analysis._Lines(st.text)

        if regina_check:
            interpreter_diags = regina.run_check(st.text, regina_path)
            for line_no, message in interpreter_diags:
                diags.append(types.Diagnostic(
                    range=lines.line_range(line_no),
                    message=message,
                    severity=types.DiagnosticSeverity.Error,
                    source="regina",
                ))

        if oorexx_check:
            interpreter_diags = oorexx.run_check(st.text, oorexx_path)
            for line_no, message in interpreter_diags:
                diags.append(types.Diagnostic(
                    range=lines.line_range(line_no),
                    message=message,
                    severity=types.DiagnosticSeverity.Error,
                    source="oorexx",
                ))

        publish(ls, uri, diags, version=st.version)

    @server.feature(types.TEXT_DOCUMENT_DID_CLOSE)
    def did_close(
        ls: LanguageServer,
        params: types.DidCloseTextDocumentParams,
    ):
        uri = params.text_document.uri
        state.pop(uri, None)
        restore_disk_document(uri)
        publish(ls, uri, [])  # clear stale squiggles

    # --------------------------------------------------------- requests

    @server.feature(types.TEXT_DOCUMENT_DOCUMENT_SYMBOL)
    def document_symbols(ls: LanguageServer,
                         params: types.DocumentSymbolParams):
        uri = params.text_document.uri
        st = state.get(uri) or parse_doc(ls, uri)
        return analysis.document_symbols(st.tree, st.text)

    @server.feature(types.WORKSPACE_SYMBOL)
    def workspace_symbols(
        ls: LanguageServer,
        params: types.WorkspaceSymbolParams,
    ):
        query = params.query.casefold()
        symbol_kinds = {
            label: kind
            for _, (kind, label) in analysis.SYMBOL_KINDS.items()
        }

        results = []

        for item in workspace_index.iter_symbols():
            symbol = item.symbol

            if query and query not in symbol.name.casefold():
                continue

            kind = symbol_kinds.get(symbol.kind)
            if kind is None:
                continue

            document = workspace_index.get_document(item.uri)
            if document is None:
                continue

            results.append(
                types.SymbolInformation(
                    name=symbol.name,
                    kind=kind,
                    location=types.Location(
                        uri=item.uri,
                        range=analysis._Lines(document.text).range(
                            symbol.declaration.start_point,
                            symbol.declaration.end_point,
                        ),
                    ),
                    container_name=item.owner_class,
                )
            )

        return results

    @server.feature(types.TEXT_DOCUMENT_DEFINITION)
    def definition(ls: LanguageServer, params: types.DefinitionParams):
        uri = params.text_document.uri
        st = state.get(uri) or parse_doc(ls, uri)
        point = _point_from_position(st.text, ls, params.position)

        # Preserve existing same-document navigation, including methods
        # and labels.
        locations = analysis.definition_at(
            st.tree, st.text, point, uri
        )
        if locations:
            return locations

        # Resolve routine calls and class references across the workspace.
        update_open_document_index(uri, st)
        target = workspace_target_at(uri, st, point)

        if target is None:
            return []

        declaration = target.symbol.declaration
        document = workspace_index.get_document(target.uri)

        if document is None:
            return []

        return [
            types.Location(
                uri=target.uri,
                range=analysis._Lines(document.text).range(
                    declaration.start_point,
                    declaration.end_point,
                ),
            )
        ]

    @server.feature(types.TEXT_DOCUMENT_COMPLETION)
    def complete(ls: LanguageServer, params: types.CompletionParams):
        uri = params.text_document.uri
        st = state.get(uri) or parse_doc(ls, uri)
        point = _point_from_position(st.text, ls, params.position)
        items = completion.completions_for(st.text, point, tree=st.tree)
        return types.CompletionList(is_incomplete=False, items=items)

    @server.feature(types.TEXT_DOCUMENT_HOVER)
    def hover_info(ls: LanguageServer, params: types.HoverParams):
        uri = params.text_document.uri
        st = state.get(uri) or parse_doc(ls, uri)
        point = _point_from_position(st.text, ls, params.position)
        symbol = analysis.symbol_at(st.tree, st.text, point)
        if symbol is not None:
            return hover.hover_for_symbol(symbol, st.text)
        word = analysis.word_at(st.text, point)
        return hover.hover_for_word(word)

    @server.feature(
        types.TEXT_DOCUMENT_SEMANTIC_TOKENS_FULL,
        types.SemanticTokensLegend(
            token_types=analysis.SEMANTIC_TOKEN_TYPES,
            token_modifiers=analysis.SEMANTIC_TOKEN_MODIFIERS,
        ),
    )
    def semantic_tokens_full(
        ls: LanguageServer, params: types.SemanticTokensParams
    ):
        uri = params.text_document.uri
        st = state.get(uri) or parse_doc(ls, uri)
        return types.SemanticTokens(
            data=analysis.semantic_tokens(st.tree, st.text)
        )

    @server.feature(
        types.TEXT_DOCUMENT_SIGNATURE_HELP,
        types.SignatureHelpOptions(trigger_characters=[","]),
    )
    def signature_help(
        ls: LanguageServer, params: types.SignatureHelpParams
    ):
        uri = params.text_document.uri
        st = state.get(uri) or parse_doc(ls, uri)
        point = _point_from_position(st.text, ls, params.position)
        return analysis.signature_help_at(st.tree, st.text, point)

    @server.feature(types.TEXT_DOCUMENT_DOCUMENT_HIGHLIGHT)
    def document_highlights(
        ls: LanguageServer, params: types.DocumentHighlightParams
    ):
        uri = params.text_document.uri
        st = state.get(uri) or parse_doc(ls, uri)
        point = _point_from_position(st.text, ls, params.position)
        return analysis.document_highlights_at(st.tree, st.text, point)

    @server.feature(types.TEXT_DOCUMENT_REFERENCES)
    def references(ls: LanguageServer, params: types.ReferenceParams):
        uri = params.text_document.uri
        st = state.get(uri) or parse_doc(ls, uri)
        point = _point_from_position(st.text, ls, params.position)

        # Documents outside the configured workspace retain the
        # existing document-local references behaviour.
        if workspace_index.get_document(uri) is None:
            return analysis.references_at(
                st.tree,
                st.text,
                point,
                uri,
                include_declaration=params.context.include_declaration,
            )

        update_open_document_index(uri, st)
        target = workspace_target_at(uri, st, point)

        if target is None:
            # Preserve existing same-document behavior for methods,
            # labels, and other locally resolved symbols.
            return analysis.references_at(
                st.tree,
                st.text,
                point,
                uri,
                include_declaration=params.context.include_declaration,
            )

        target_key = (target.uri, target.symbol.id)
        locations = []

        for document_uri, document in workspace_index.iter_documents():
            lines = analysis._Lines(document.text)

            if params.context.include_declaration:
                for symbol in document.model.symbols:
                    if (document_uri, symbol.id) != target_key:
                        continue

                    source_range = symbol.declaration
                    locations.append(
                        types.Location(
                            uri=document_uri,
                            range=lines.range(
                                source_range.start_point,
                                source_range.end_point,
                            ),
                        )
                    )

            for reference in document.references:
                result = workspace_index.resolve_reference(
                    document_uri,
                    reference,
                )

                if result.status not in {"local", "workspace"}:
                    continue

                if not any(
                    (candidate.uri, candidate.symbol.id) == target_key
                    for candidate in result.candidates
                ):
                    continue

                source_range = reference.range
                locations.append(
                    types.Location(
                        uri=document_uri,
                        range=lines.range(
                            source_range.start_point,
                            source_range.end_point,
                        ),
                    )
                )

        locations.sort(key=lambda item: (
            item.uri,
            item.range.start.line,
            item.range.start.character,
        ))

        return locations


    @server.feature(types.TEXT_DOCUMENT_RENAME)
    def rename(ls: LanguageServer, params: types.RenameParams):
        uri = params.text_document.uri
        st = state.get(uri) or parse_doc(ls, uri)
        point = _point_from_position(st.text, ls, params.position)

        # Preserve document-local rename for files outside the workspace.
        if workspace_index.get_document(uri) is None:
            edits = analysis.rename_edits_at(
                st.tree, st.text, point, params.new_name
            )
            if not edits:
                return None
            return types.WorkspaceEdit(changes={uri: edits})

        update_open_document_index(uri, st)
        target = workspace_target_at(uri, st, point)

        # Preserve existing behaviour for methods, labels, and other
        # symbols not yet supported by workspace-wide resolution.
        if target is None:
            edits = analysis.rename_edits_at(
                st.tree, st.text, point, params.new_name
            )
            if not edits:
                return None
            return types.WorkspaceEdit(changes={uri: edits})

        document = workspace_index.get_document(target.uri)
        if document is None:
            return None

        # Ask the existing rename implementation to validate the new
        # name and construct the declaration edit. This also preserves
        # quotes around string-valued class declarations.
        declaration = target.symbol.declaration
        row, byte_col = declaration.start_point
        line = document.text.splitlines()[row]
        char_col = len(line.encode("utf-8")[:byte_col].decode("utf-8"))

        declaration_edits = analysis.rename_edits_at(
            document.tree,
            document.text,
            (row, char_col),
            params.new_name,
        )
        if not declaration_edits:
            return None

        target_key = (target.uri, target.symbol.id)
        changes: dict[str, list[types.TextEdit]] = {
            target.uri: [declaration_edits[0]]
        }

        # Find every reference that resolves to this exact declaration.
        for document_uri, indexed in workspace_index.iter_documents():
            lines = analysis._Lines(indexed.text)

            for reference in indexed.references:
                result = workspace_index.resolve_reference(
                    document_uri,
                    reference,
                )

                if result.status not in {"local", "workspace"}:
                    continue

                if not any(
                    (candidate.uri, candidate.symbol.id) == target_key
                    for candidate in result.candidates
                ):
                    continue

                source_range = reference.range
                changes.setdefault(document_uri, []).append(
                    types.TextEdit(
                        range=lines.range(
                            source_range.start_point,
                            source_range.end_point,
                        ),
                        new_text=params.new_name,
                    )
                )

        return types.WorkspaceEdit(changes=changes)


    async def get_keyword_case(ls: LanguageServer) -> str:
        client_capabilities = ls.protocol.client_capabilities
        workspace_capabilities = getattr(
            client_capabilities, "workspace", None
        )

        if not getattr(workspace_capabilities, "configuration", False):
            return "capitalized"

        try:
            settings = await ls.workspace_configuration_async(
                types.ConfigurationParams(
                    items=[
                        types.ConfigurationItem(section="rexx-lsp")
                    ]
                )
            )
        except Exception:
            logger.warning("Unable to retrieve workspace configuration")
            return "capitalized"

        if not settings or not isinstance(settings[0], dict):
            return "capitalized"

        keyword_case = settings[0].get("keywordCase")
        if keyword_case not in {"uppercase", "lowercase", "capitalized"}:
            return "capitalized"

        return keyword_case

    @server.feature(types.TEXT_DOCUMENT_FORMATTING)
    async def format_document(
        ls: LanguageServer,
        params: types.DocumentFormattingParams,
    ) -> list[types.TextEdit]:
        uri = params.text_document.uri
        doc = ls.workspace.get_text_document(uri)
        original = doc.source

        st = state.get(uri)
        if st is None or st.text != original:
            st = parse_doc(ls, uri)

        keyword_case = await get_keyword_case(ls)

        formatted = formatting.format_text(
            original,
            tab_size=params.options.tab_size,
            insert_spaces=params.options.insert_spaces,
            keyword_case=keyword_case,
            tree=st.tree,
        )
        if formatted == original:
            return []
        return [
            types.TextEdit(
                range=_full_range(original),
                new_text=formatted,
            )
        ]

    return server


def _edit_tree(tree: Tree, text: str, change) -> tuple[Tree, str]:
    """Apply one LSP content change to a source snapshot and its tree.

    LSP positions are UTF-16 code units; Tree-sitter offsets and columns
    are UTF-8 bytes. Changes in one notification are applied sequentially.
    """
    edit_range = change.range
    if edit_range is None:
        start = 0
        end = len(text)
    else:
        start = _offset_from_position(text, edit_range.start)
        end = _offset_from_position(text, edit_range.end)
        if end < start:
            raise ValueError("LSP change range ends before it starts")

    replacement = change.text
    updated = text[:start] + replacement + text[end:]

    start_byte = len(text[:start].encode("utf-8"))
    old_end_byte = len(text[:end].encode("utf-8"))
    new_end_byte = start_byte + len(replacement.encode("utf-8"))

    start_point = _point_at_offset(text, start)
    old_end_point = _point_at_offset(text, end)
    new_end_point = _point_at_offset(updated, start + len(replacement))

    tree.edit(
        start_byte=start_byte,
        old_end_byte=old_end_byte,
        new_end_byte=new_end_byte,
        start_point=start_point,
        old_end_point=old_end_point,
        new_end_point=new_end_point,
    )
    return tree, updated


def _offset_from_position(text: str, position: types.Position) -> int:
    """Convert an LSP UTF-16 position to a Python string offset."""
    lines = text.split("\n")
    row = min(max(0, position.line), len(lines) - 1)
    line = lines[row]
    body = line[:-1] if line.endswith("\r") else line
    column = _utf16_to_char(body, position.character)
    return sum(len(part) + 1 for part in lines[:row]) + column


def _point_at_offset(text: str, offset: int) -> tuple[int, int]:
    """Return a Tree-sitter (row, byte-column) for a Python offset."""
    prefix = text[:offset]
    row = prefix.count("\n")
    column = len(prefix.rsplit("\n", 1)[-1].encode("utf-8"))
    return row, column


def _point_from_position(
    text: str,
    ls: LanguageServer,
    position: types.Position,
) -> tuple[int, int]:
    """LSP position (utf-16 units) -> (row, char col) for analysis."""
    lines = text.split("\n")
    row = min(max(0, position.line), len(lines) - 1)
    line = lines[row]
    col = _utf16_to_char(line, position.character)
    return row, col


def _utf16_to_char(line: str, units: int) -> int:
    n = 0
    for index, ch in enumerate(line):
        width = 2 if ord(ch) > 0xFFFF else 1
        if n + width > units:
            return index
        n += width
    return len(line)


def _full_range(text: str) -> types.Range:
    lines = text.split("\n")
    last_line = len(lines) - 1
    last_char = len(lines[-1]) if lines else 0
    return types.Range(
        start=types.Position(line=0, character=0),
        end=types.Position(line=last_line, character=last_char),
    )


def _parse_incrementally(parser, tree, text, changes):
    """Apply ordered edits and parse using the previous Tree-sitter tree."""
    for change in changes:
        tree, text = _edit_tree(tree, text, change)

    tree = parser.parse(text.encode("utf-8"), tree)
    return tree, text
