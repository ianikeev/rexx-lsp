# rexx-lsp

Language server for **Rexx** and **ooRexx**, intended for Eglot (and other LSP clients).

## Features

- Diagnostics from tree-sitter `ERROR`/`MISSING` nodes
- Structural warnings (e.g. `SELECT` without `OTHERWISE`)
- `textDocument/documentSymbol` for `::CLASS`, `::METHOD`, `::ROUTINE`, `::ATTRIBUTE`, `::CONSTANT`, labels
- `textDocument/definition` (case-insensitive, single-file)
- `textDocument/completion` (ooRexx-first directives/options + keywords + built-ins)
- `textDocument/hover` (docs for directives/keywords/common built-ins)
- `textDocument/signatureHelp` (parameters for resolved same-document `CALL` routines)
- `textDocument/semanticTokens` (syntax and document-resolved symbol highlighting)
- `textDocument/references` (same-file symbol references)
- `textDocument/rename` (safe same-file rename for known symbols)
- `textDocument/formatting` (conservative indentation formatter)
- Optional `--regina-check` pass on save for classic Rexx

## Diagnostics

The server publishes diagnostics from the Tree-sitter parse on document
open, change, and save. Diagnostics are refreshed after each document
change and cleared when the document is closed.

Syntax errors are reported from Tree-sitter `ERROR` and `MISSING` nodes.
The server also reports selected structural warnings, such as a `SELECT`
statement without an `OTHERWISE` clause.

Diagnostic ranges use LSP UTF-16 character positions.

The optional `--regina-check` flag enables an additional interpreter
check on save for classic Rexx files. It is separate from the built-in
Tree-sitter diagnostics and is not required for normal operation.

## Formatting

The document formatter normalizes indentation for common Rexx/ooRexx
structural constructs and supports configurable keyword casing.

The `rexx-lsp.keywordCase` workspace setting accepts:

- `capitalized` (default): `Say`, `If`, `::Method`
- `uppercase`: `SAY`, `IF`, `::METHOD`
- `lowercase`: `say`, `if`, `::method`

If the setting is unavailable or contains an unsupported value,
`capitalized` is used.

## Install

```sh
pip install -e ".[dev]"
```

Or from GitHub:

```sh
pip install "rexx-lsp @ git+https://github.com/ianikeev/rexx-lsp.git"
```

## Grammar lookup

`rexx-lsp` loads `rexx.so` in this order:

1. `$REXX_TS_GRAMMAR`
2. `./rexx.so` (inside this repo)
3. `../tree-sitter-rexx/rexx.so` (sibling checkout)
4. `~/.emacs.d/tree-sitter/rexx.so`
5. `~/.tree-sitter/rexx.so`
6. build in `~/.cache/rexx-lsp/rexx.so` from `src/` (local or sibling grammar checkout)

## Run

```sh
rexx-lsp
rexx-lsp --regina-check
rexx-lsp --tcp --port 8888
```

## Test

```sh
make test
```
