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

from rexx_lsp import analysis, completion, formatting, hover, regina
from rexx_lsp.grammar import load_language

logger = logging.getLogger(__name__)

DIAG_SOURCE = "rexx-lsp"


class _DocState:
    """Parse tree + source snapshot for one open document."""

    __slots__ = ("tree", "text")

    def __init__(self, tree: Tree, text: str) -> None:
        self.tree = tree
        self.text = text


def create_server(
    regina_check: bool = False,
    regina_path: str = "regina",
    language: Language | None = None,
) -> LanguageServer:
    """Build the server instance (dependency-injected for tests)."""
    if language is None:
        language = load_language()
    parser = Parser(language)

    state: dict[str, _DocState] = {}
    server = LanguageServer("rexx-lsp", __import__("rexx_lsp").__version__)

    # ---------------------------------------------------------- helpers

    def parse_doc(ls: LanguageServer, uri: str) -> _DocState | None:
        doc = ls.workspace.get_text_document(uri)
        text = doc.source
        tree = parser.parse(text.encode("utf-8"))
        st = _DocState(tree, text)
        state[uri] = st
        return st

    def publish(ls: LanguageServer, uri: str, diags: list) -> None:
        diags.sort(key=lambda d: (
            d.range.start.line,
            d.range.start.character,
            d.range.end.line,
            d.range.end.character,
            d.source or "",
            str(d.code or ""),
        ))
        ls.text_document_publish_diagnostics(
            types.PublishDiagnosticsParams(uri=uri, diagnostics=diags)
        )

    def publish_full(ls: LanguageServer, uri: str, st: _DocState) -> None:
        publish(ls, uri, analysis.collect_diagnostics(st.tree, st.text))

    # ----------------------------------------------------- notifications

    @server.feature(types.TEXT_DOCUMENT_DID_OPEN)
    def did_open(ls: LanguageServer, params: types.DidOpenTextDocumentParams):
        publish_full(ls, params.text_document.uri, parse_doc(ls, params.text_document.uri))

    @server.feature(types.TEXT_DOCUMENT_DID_CHANGE)
    def did_change(ls: LanguageServer,
                   params: types.DidChangeTextDocumentParams):
        publish_full(ls, params.text_document.uri, parse_doc(ls, params.text_document.uri))

    @server.feature(types.TEXT_DOCUMENT_DID_SAVE)
    def did_save(ls: LanguageServer, params: types.DidSaveTextDocumentParams):
        uri = params.text_document.uri
        st = parse_doc(ls, uri)
        diags = analysis.collect_diagnostics(st.tree, st.text)
        if regina_check:
            interpreter_diags = regina.run_check(st.text, regina_path)
            for line_no, message in interpreter_diags:
                diags.append(types.Diagnostic(
                    range=analysis._Lines(st.text).line_range(line_no),
                    message=message,
                    severity=types.DiagnosticSeverity.Error,
                    source="regina",
                ))
        publish(ls, uri, diags)

    @server.feature(types.TEXT_DOCUMENT_DID_CLOSE)
    def did_close(ls: LanguageServer,
                  params: types.DidCloseTextDocumentParams):
        uri = params.text_document.uri
        state.pop(uri, None)
        publish(ls, uri, [])  # clear stale squiggles

    # --------------------------------------------------------- requests

    @server.feature(types.TEXT_DOCUMENT_DOCUMENT_SYMBOL)
    def document_symbols(ls: LanguageServer,
                         params: types.DocumentSymbolParams):
        uri = params.text_document.uri
        st = state.get(uri) or parse_doc(ls, uri)
        return analysis.document_symbols(st.tree, st.text)

    @server.feature(types.TEXT_DOCUMENT_DEFINITION)
    def definition(ls: LanguageServer, params: types.DefinitionParams):
        uri = params.text_document.uri
        st = state.get(uri) or parse_doc(ls, uri)
        point = _point_from_position(st.text, ls, params.position)
        return analysis.definition_at(st.tree, st.text, point, uri)

    @server.feature(types.TEXT_DOCUMENT_COMPLETION)
    def complete(ls: LanguageServer, params: types.CompletionParams):
        uri = params.text_document.uri
        st = state.get(uri) or parse_doc(ls, uri)
        point = _point_from_position(st.text, ls, params.position)
        items = completion.completions_for(st.text, point)
        return types.CompletionList(is_incomplete=False, items=items)

    @server.feature(types.TEXT_DOCUMENT_HOVER)
    def hover_info(ls: LanguageServer, params: types.HoverParams):
        uri = params.text_document.uri
        st = state.get(uri) or parse_doc(ls, uri)
        point = _point_from_position(st.text, ls, params.position)
        word = analysis.word_at(st.text, point)
        return hover.hover_for_word(word)

    @server.feature(types.TEXT_DOCUMENT_REFERENCES)
    def references(ls: LanguageServer, params: types.ReferenceParams):
        uri = params.text_document.uri
        st = state.get(uri) or parse_doc(ls, uri)
        point = _point_from_position(st.text, ls, params.position)
        word = analysis.word_at(st.text, point)
        return analysis.references_at(
            st.tree,
            st.text,
            word,
            uri,
            include_declaration=params.context.include_declaration,
        )

    @server.feature(types.TEXT_DOCUMENT_RENAME)
    def rename(ls: LanguageServer, params: types.RenameParams):
        uri = params.text_document.uri
        st = state.get(uri) or parse_doc(ls, uri)
        point = _point_from_position(st.text, ls, params.position)
        word = analysis.word_at(st.text, point)
        edits = analysis.rename_edits_at(
            st.tree,
            st.text,
            word,
            params.new_name,
        )
        if not edits:
            return None
        return types.WorkspaceEdit(changes={uri: edits})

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
        if n >= units:
            return index
        n += 2 if ord(ch) > 0xFFFF else 1
    return len(line)


def _full_range(text: str) -> types.Range:
    lines = text.split("\n")
    last_line = len(lines) - 1
    last_char = len(lines[-1]) if lines else 0
    return types.Range(
        start=types.Position(line=0, character=0),
        end=types.Position(line=last_line, character=last_char),
    )
