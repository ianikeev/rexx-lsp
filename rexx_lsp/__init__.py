# SPDX-License-Identifier: GPL-3.0-or-later
"""
rexx-lsp — a language server for Rexx and ooRexx.

Built on the tree-sitter-rexx grammar that lives in the parent
repository (or in a sibling ``tree-sitter-rexx`` checkout): the
server loads (or builds) the very same ``rexx.so`` that the Emacs
tree-sitter mode uses, so what the editor highlights and what the
server diagnoses can never drift apart.

Phase 1 features:

* diagnostics        — ERROR/MISSING nodes from the tree-sitter parse,
                       plus (optionally, ``--regina-check``) a
                       ``regina -c`` pass when a document is saved;
* document symbols   — ::CLASS/::METHOD/::ROUTINE/::ATTRIBUTE/
                       ::CONSTANT outline and labels;
* go-to-definition   — labels, ::ROUTINE, ::METHOD and ::ATTRIBUTE
                       names (single file: all locations live in the
                       document itself);
* completion         — ooRexx-first directives/options, core keywords
                       and built-in functions;
* hover              — short docs for ooRexx directives, keywords and
                       common built-ins;
* references/rename  — same-file symbol references and safe rename for
                       known directives/labels;
* document formatting — conservative indentation of common
                        Rexx/ooRexx structural forms.
"""

__version__ = "0.4.0"
