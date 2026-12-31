# SPDX-License-Identifier: GPL-3.0-or-later
"""End-to-end test: drive `python -m rexx_lsp` over real LSP JSON-RPC.

Speaks the same wire protocol Eglot speaks (Content-Length framing on
stdio), exercising initialize -> didOpen -> documentSymbol ->
definition -> completion -> hover -> references -> rename ->
formatting -> shutdown -> exit.

The client runs a background pump thread that demultiplexes the
stream: responses are matched to requests by id, stray server->client
notifications (dynamic registrations and friends) are buffered until
a wait_notification() call asks for them.  Everything has a timeout,
so a misbehaving server fails the test instead of hanging pytest.
"""

from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

LSP_DIR = Path(__file__).resolve().parents[1]
from conftest import CLIENT_TEXT  # noqa: E402

READ_TIMEOUT = 15.0


class LspProcess:
    """A minimal synchronous LSP client for tests."""

    def __init__(self, extra_args: tuple = ()) -> None:
        env = dict(os.environ)
        env.setdefault("PYTHONPATH", str(LSP_DIR))
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "rexx_lsp", *extra_args],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        self._id = 0
        self.configuration: dict[str, dict] = {}
        self._inbox: queue.Queue = queue.Queue()
        self._pending: list[dict] = []
        threading.Thread(target=self._pump, daemon=True).start()

    # -------------------------------------------------------- the pump

    def _pump(self) -> None:
        try:
            while True:
                headers: dict[str, str] = {}
                while True:
                    line = self.proc.stdout.readline()
                    if not line:  # EOF — server is gone
                        self._inbox.put(None)
                        return
                    text = line.decode("ascii", "replace").rstrip("\r\n")
                    if text == "":
                        if "content-length" in headers:
                            break
                        continue
                    key, _, value = text.partition(":")
                    headers[key.strip().lower()] = value.strip()
                body = self.proc.stdout.read(int(headers["content-length"]))
                self._inbox.put(json.loads(body.decode("utf-8")))
        except Exception:
            self._inbox.put(None)

    def _next_msg(self, timeout: float = READ_TIMEOUT) -> dict:
        msg = self._inbox.get(timeout=timeout)
        if msg is None:
            raise AssertionError("server closed the stream unexpectedly")
        return msg

    # ----------------------------------------------------------- client

    def send(self, obj: dict) -> None:
        body = json.dumps(obj).encode("utf-8")
        self.proc.stdin.write(
            f"Content-Length: {len(body)}\r\n\r\n".encode() + body
        )
        self.proc.stdin.flush()

    def notify(self, method: str, params: dict) -> None:
        self.send({"jsonrpc": "2.0", "method": method, "params": params})

    def request(self, method: str, params: dict):
        """Send a request; return its result (raises on JSON-RPC error)."""
        self._id += 1
        rid = self._id
        self.send({"jsonrpc": "2.0", "id": rid, "method": method,
                   "params": params})
        while True:
            msg = self._next_msg()
            if msg.get("method") == "workspace/configuration":
                items = (msg.get("params") or {}).get("items", [])
                result = [
                    self.configuration.get(item.get("section"), {})
                    for item in items
                ]
                self.send({
                    "jsonrpc": "2.0",
                    "id": msg["id"],
                    "result": result,
                })
                continue
            if msg.get("id") == rid and ("result" in msg or "error" in msg):
                if "error" in msg:
                    raise AssertionError(f"{method} failed: {msg['error']}")
                return msg.get("result")
            self._pending.append(msg)  # notification or server->client req

    def wait_notification(self, method: str, uri: str | None = None) -> dict:
        """Return the next notification of *method* (buffered ones first)."""
        for index, msg in enumerate(self._pending):
            if msg.get("method") == method and self._uri_ok(msg, uri):
                return self._pending.pop(index)
        deadline = time.monotonic() + READ_TIMEOUT
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AssertionError(f"no {method} notification received")
            msg = self._next_msg(timeout=remaining)
            if msg.get("method") == method and self._uri_ok(msg, uri):
                return msg
            self._pending.append(msg)

    @staticmethod
    def _uri_ok(msg: dict, uri: str | None) -> bool:
        return uri is None or (msg.get("params") or {}).get("uri") == uri

    def close(self) -> None:
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=10)
        except Exception:
            self.proc.kill()


@pytest.fixture()
def server():
    # a fresh server per test: the LSP lifecycle ends with `exit`,
    # which terminates the previous process on purpose
    lsp = LspProcess()
    try:
        yield lsp
    finally:
        lsp.close()


def _uri(tmp_path: Path) -> str:
    return (tmp_path / "sample.rex").as_uri()


def test_full_session(server, tmp_path):
    uri = _uri(tmp_path)

    # -- initialize ----------------------------------------------------
    result = server.request("initialize", {
        "processId": os.getpid(),
        "rootUri": None,
        "capabilities": {},
    })
    caps = result["capabilities"]
    assert caps.get("documentSymbolProvider")
    assert caps.get("definitionProvider")
    assert "completionProvider" in caps
    assert caps.get("hoverProvider")
    assert caps.get("referencesProvider")
    assert caps.get("documentHighlightProvider")
    assert caps.get("signatureHelpProvider")
    assert caps.get("semanticTokensProvider")
    assert caps.get("renameProvider")
    assert caps.get("documentFormattingProvider")
    server.notify("initialized", {})

    # -- didOpen + diagnostics notification ----------------------------
    server.notify("textDocument/didOpen", {
        "textDocument": {
            "uri": uri, "languageId": "rexx", "version": 1,
            "text": CLIENT_TEXT,
        }
    })
    diag_msg = server.wait_notification("textDocument/publishDiagnostics",
                                        uri)
    assert diag_msg["params"]["diagnostics"] == []  # CLIENT_TEXT is clean

    # -- documentSymbol --------------------------------------------------
    result = server.request("textDocument/documentSymbol",
                            {"textDocument": {"uri": uri}})

    def _all(syms):
        for sym in syms:
            yield sym["name"]
            yield from _all(sym.get("children") or [])

    names = set(_all(result))
    assert {"Account", "init", "deposit", "balance", "limit",
            "helper", "FOO", "CALLER"} <= names

    # -- definition on `call foo` ---------------------------------------
    lines = CLIENT_TEXT.split("\n")
    line_no = next(i for i, l in enumerate(lines)
                   if l.strip().startswith("call foo"))
    result = server.request("textDocument/definition", {
        "textDocument": {"uri": uri},
        "position": {"line": line_no,
                     "character": lines[line_no].index("foo")},
    })
    # result is a single Location (or a list) — both are valid LSP
    locations = result if isinstance(result, list) else [result]
    assert locations, "definition must resolve to ::routine FOO"
    assert all(loc["uri"] == uri for loc in locations)

    # -- completion -----------------------------------------------------
    comp_uri = (tmp_path / "comp.rex").as_uri()
    comp_text = "::me\nsa\n"
    server.notify("textDocument/didOpen", {
        "textDocument": {
            "uri": comp_uri, "languageId": "rexx", "version": 1,
            "text": comp_text,
        }
    })
    server.wait_notification("textDocument/publishDiagnostics", comp_uri)
    result = server.request("textDocument/completion", {
        "textDocument": {"uri": comp_uri},
        "position": {"line": 0, "character": 4},
    })
    labels = {item["label"] for item in result.get("items", [])}
    assert "::METHOD" in labels

    result = server.request("textDocument/completion", {
        "textDocument": {"uri": comp_uri},
        "position": {"line": 1, "character": 2},
    })
    labels = {item["label"] for item in result.get("items", [])}
    assert "SAY" in labels

    # -- hover ----------------------------------------------------------
    result = server.request("textDocument/hover", {
        "textDocument": {"uri": uri},
        "position": {"line": line_no,
                     "character": lines[line_no].index("call") + 1},
    })
    assert result
    assert "CALL" in result["contents"]["value"]

    # Resolved document symbols show their declaration, not just token docs.
    result = server.request("textDocument/hover", {
        "textDocument": {"uri": uri},
        "position": {"line": line_no,
                     "character": lines[line_no].index("foo") + 1},
    })
    assert result
    assert "**Routine** `FOO`" in result["contents"]["value"]
    assert "::routine FOO" in result["contents"]["value"]

    # -- document highlights --------------------------------------------
    result = server.request("textDocument/documentHighlight", {
        "textDocument": {"uri": uri},
        "position": {
            "line": line_no,
            "character": lines[line_no].index("foo"),
        },
    })
    assert result
    assert len(result) >= 2
    assert {item["kind"] for item in result} == {2, 3}

    # -- semantic tokens ------------------------------------------------
    result = server.request("textDocument/semanticTokens/full", {
        "textDocument": {"uri": uri},
    })
    token_data = result["data"]
    assert token_data and len(token_data) % 5 == 0
    legend = caps["semanticTokensProvider"]["legend"]["tokenTypes"]
    assert "class" in legend and "function" in legend and "keyword" in legend

    # -- references -----------------------------------------------------
    result = server.request("textDocument/references", {
        "textDocument": {"uri": uri},
        "position": {"line": line_no, "character": lines[line_no].index("foo")},
        "context": {"includeDeclaration": True},
    })
    assert result
    assert len(result) >= 2

    # -- rename ---------------------------------------------------------
    result = server.request("textDocument/rename", {
        "textDocument": {"uri": uri},
        "position": {"line": line_no, "character": lines[line_no].index("foo")},
        "newName": "BAR",
    })
    assert result
    edits = (result.get("changes") or {}).get(uri, [])
    assert len(edits) >= 2
    assert all(edit["newText"] == "BAR" for edit in edits)

    # -- formatting -----------------------------------------------------
    messy_uri = (tmp_path / "messy.rex").as_uri()
    messy = (
        "::routine foo\n"
        "say 'x'\n"
        "do i = 1 to 2\n"
        "say i\n"
        "end\n"
    )
    server.notify("textDocument/didOpen", {
        "textDocument": {
            "uri": messy_uri, "languageId": "rexx", "version": 1,
            "text": messy,
        }
    })
    server.wait_notification("textDocument/publishDiagnostics", messy_uri)
    edits = server.request("textDocument/formatting", {
        "textDocument": {"uri": messy_uri},
        "options": {"tabSize": 2, "insertSpaces": True},
    })
    assert edits
    formatted = edits[0]["newText"]
    assert "  Say 'x'" in formatted
    assert "    Say i" in formatted

    # -- shutdown / exit -------------------------------------------------
    result = server.request("shutdown", {})
    assert result is None
    server.notify("exit", {})
    assert server.proc.wait(timeout=10) == 0


@pytest.mark.parametrize(
    ("keyword_case", "expected"),
    [
        (
            "uppercase",
            "::ROUTINE foo\n"
            "  SAY 'x'\n"
            "  DO i = 1 TO 2\n"
            "    SAY i\n"
            "  END\n",
        ),
        (
            "lowercase",
            "::routine foo\n"
            "  say 'x'\n"
            "  do i = 1 to 2\n"
            "    say i\n"
            "  end\n",
        ),
        (
            "capitalized",
            "::Routine foo\n"
            "  Say 'x'\n"
            "  Do i = 1 To 2\n"
            "    Say i\n"
            "  End\n",
        ),
    ],
)
def test_formatting_uses_workspace_keyword_case(
    tmp_path, keyword_case, expected
):
    server = LspProcess()
    try:
        server.configuration["rexx-lsp"] = {
            "keywordCase": keyword_case,
        }

        server.request("initialize", {
            "processId": os.getpid(),
            "rootUri": None,
            "capabilities": {
                "workspace": {
                    "configuration": True,
                },
            },
        })
        server.notify("initialized", {})

        uri = (tmp_path / f"{keyword_case}.rex").as_uri()
        source = (
            "::routine foo\n"
            "say 'x'\n"
            "do i = 1 to 2\n"
            "say i\n"
            "end\n"
        )

        server.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": uri,
                "languageId": "rexx",
                "version": 1,
                "text": source,
            },
        })
        server.wait_notification("textDocument/publishDiagnostics", uri)

        edits = server.request("textDocument/formatting", {
            "textDocument": {"uri": uri},
            "options": {"tabSize": 2, "insertSpaces": True},
        })

        assert edits
        assert edits[0]["newText"] == expected

        result = server.request("shutdown", {})
        assert result is None
        server.notify("exit", {})
        assert server.proc.wait(timeout=10) == 0
    finally:
        server.close()



def test_signature_help_for_local_routine_call(server, tmp_path):
    uri = _uri(tmp_path)
    source = """\
::routine sum
  use arg left, right
  return left + right

::routine caller
  call sum 10, 20
"""
    initialized = server.request("initialize", {
        "processId": os.getpid(),
        "rootUri": None,
        "capabilities": {},
    })
    signature_provider = initialized["capabilities"].get(
        "signatureHelpProvider"
    )
    assert signature_provider
    assert signature_provider.get("triggerCharacters") == [","]
    server.notify("initialized", {})
    server.notify("textDocument/didOpen", {
        "textDocument": {
            "uri": uri,
            "languageId": "rexx",
            "version": 1,
            "text": source,
        }
    })
    server.wait_notification("textDocument/publishDiagnostics", uri)

    result = server.request("textDocument/signatureHelp", {
        "textDocument": {"uri": uri},
        "position": {
            "line": 5,
            "character": source.splitlines()[5].index("20") + 1,
        },
    })
    assert result
    assert result["signatures"][0]["label"] == "sum(left, right)"
    assert result["activeParameter"] == 1
    assert [p["label"] for p in result["signatures"][0]["parameters"]] == [
        "left", "right",
    ]

    server.request("shutdown", {})
    server.notify("exit", {})
    assert server.proc.wait(timeout=10) == 0


def test_oo_rexx_definition_requests(server, tmp_path):
    uri = _uri(tmp_path)
    source = """\
::CLASS BuildConfig
::METHOD isValid
    return 1

config = .BuildConfig~new()
config~isValid()
"""

    # Initialize the LSP session.
    server.request("initialize", {
        "processId": os.getpid(),
        "rootUri": None,
        "capabilities": {},
    })
    server.notify("initialized", {})

    # Open the ooRexx document.
    server.notify("textDocument/didOpen", {
        "textDocument": {
            "uri": uri,
            "languageId": "rexx",
            "version": 1,
            "text": source,
        }
    })
    server.wait_notification("textDocument/publishDiagnostics", uri)

    lines = source.splitlines()

    def definition(line_no, token):
        return server.request("textDocument/definition", {
            "textDocument": {"uri": uri},
            "position": {
                "line": line_no,
                "character": lines[line_no].index(token) + 2,
            },
        })

    # .BuildConfig -> ::CLASS BuildConfig
    result = definition(4, "BuildConfig")
    assert result, "expected a definition for BuildConfig"
    assert result[0]["range"]["start"] == {"line": 0, "character": 8}

    # config~isValid() -> ::METHOD isValid
    result = definition(5, "isValid")
    assert result, "expected a definition for isValid"
    assert result[0]["range"]["start"] == {"line": 1, "character": 9}

    # ~new has no source declaration.
    result = definition(4, "new")
    assert result == []


def test_diagnostics_after_erroring_edit(server, tmp_path):
    """Diagnostics are published on open, refreshed on change, and cleared on close."""
    uri = (tmp_path / "broken.rex").as_uri()
    broken = "do i = 1 to 3\nsay 'no end'\n"

    # proper lifecycle: no client may send didOpen before initialize
    server.request("initialize", {
        "processId": os.getpid(), "rootUri": None, "capabilities": {},
    })
    server.notify("initialized", {})

    server.notify("textDocument/didOpen", {
        "textDocument": {"uri": uri, "languageId": "rexx",
                         "version": 1, "text": broken}
    })
    msg = server.wait_notification("textDocument/publishDiagnostics", uri)
    diags = msg["params"]["diagnostics"]
    assert diags, "unterminated DO must surface as a diagnostic"
    assert any(
        d.get("code") in ("missing-token", "syntax-error")
        for d in diags
    ), diags

    # a valid full-document change must replace the previous diagnostics
    server.notify("textDocument/didChange", {
        "textDocument": {"uri": uri, "version": 2},
        "contentChanges": [{"text": "say 'fixed'\n"}],
    })
    msg = server.wait_notification("textDocument/publishDiagnostics", uri)
    assert msg["params"]["diagnostics"] == []

    # close clears diagnostics
    server.notify("textDocument/didClose", {"textDocument": {"uri": uri}})
    msg = server.wait_notification("textDocument/publishDiagnostics", uri)
    assert msg["params"]["diagnostics"] == []


@pytest.mark.skipif(shutil.which("regina") is None, reason="regina not on PATH")
def test_regina_check_on_save(tmp_path):
    """--regina-check: didSave adds Regina diagnostics for classic Rexx,
    preserves Tree-sitter diagnostics, replaces stale diagnostics, and
    skips ooRexx files."""
    lsp = LspProcess(extra_args=("--regina-check",))
    try:
        lsp.request("initialize", {
            "processId": os.getpid(), "rootUri": None, "capabilities": {},
        })
        lsp.notify("initialized", {})

        # Classic Rexx with a deliberate syntax error.
        uri = (tmp_path / "classic.rex").as_uri()
        lsp.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": uri,
                "languageId": "rexx",
                "version": 1,
                "text": "nonsense = 1\nif then\nsay 2\n",
            }
        })
        lsp.wait_notification("textDocument/publishDiagnostics", uri)

        lsp.notify("textDocument/didSave", {"textDocument": {"uri": uri}})
        msg = lsp.wait_notification("textDocument/publishDiagnostics", uri)
        diagnostics = msg["params"]["diagnostics"]

        regina_diags = [
            d for d in diagnostics if d.get("source") == "regina"
        ]
        assert len(regina_diags) == 1
        assert regina_diags[0]["range"] == {
            "start": {"line": 1, "character": 0},
            "end": {"line": 1, "character": 7},
        }
        assert any(d.get("source") == "rexx-lsp" for d in diagnostics)

        # Fix the source and save again: both diagnostic sources must clear.
        lsp.notify("textDocument/didChange", {
            "textDocument": {"uri": uri, "version": 2},
            "contentChanges": [{"text": "say 2\n"}],
        })
        lsp.wait_notification("textDocument/publishDiagnostics", uri)

        lsp.notify("textDocument/didSave", {"textDocument": {"uri": uri}})
        msg = lsp.wait_notification("textDocument/publishDiagnostics", uri)
        diagnostics = msg["params"]["diagnostics"]

        assert not any(d.get("source") == "regina" for d in diagnostics)
        assert not any(d.get("source") == "rexx-lsp" for d in diagnostics)

        # An ooRexx file: Regina must skip interpreter validation.
        uri2 = (tmp_path / "oo.cls.rex").as_uri()
        lsp.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": uri2,
                "languageId": "rexx",
                "version": 1,
                "text": '::class "A"\n::method init\nreturn\n',
            }
        })
        lsp.wait_notification("textDocument/publishDiagnostics", uri2)

        lsp.notify("textDocument/didSave", {"textDocument": {"uri": uri2}})
        msg = lsp.wait_notification("textDocument/publishDiagnostics", uri2)

        assert not any(
            d.get("source") == "regina"
            for d in msg["params"]["diagnostics"]
        )
    finally:
        lsp.close()


@pytest.mark.skipif(shutil.which("rexxc") is None, reason="rexxc not on PATH")
def test_oorexx_check_on_save(tmp_path):
    """--oorexx-check: didSave adds ooRexx diagnostics and clears them
    after the source is corrected."""
    lsp = LspProcess(extra_args=("--oorexx-check",))
    try:
        lsp.request("initialize", {
            "processId": os.getpid(), "rootUri": None, "capabilities": {},
        })
        lsp.notify("initialized", {})

        uri = (tmp_path / "invalid.rex").as_uri()
        lsp.notify("textDocument/didOpen", {
            "textDocument": {
                "uri": uri,
                "languageId": "rexx",
                "version": 1,
                "text": "::routine\n  say 'invalid'\n",
            }
        })
        lsp.wait_notification("textDocument/publishDiagnostics", uri)

        lsp.notify("textDocument/didSave", {"textDocument": {"uri": uri}})
        msg = lsp.wait_notification("textDocument/publishDiagnostics", uri)
        assert any(
            d.get("source") == "oorexx"
            for d in msg["params"]["diagnostics"]
        )
        oorexx_diags = [
            d for d in msg["params"]["diagnostics"]
            if d.get("source") == "oorexx"
        ]
        assert len(oorexx_diags) == 1
        assert oorexx_diags[0]["range"] == {
            "start": {"line": 0, "character": 0},
            "end": {"line": 0, "character": 9},
        }
        assert any(
            d.get("source") == "rexx-lsp"
            for d in msg["params"]["diagnostics"]
        )

        # Correct the source and save again: the old ooRexx diagnostic
        # must be replaced, not retained.
        lsp.notify("textDocument/didChange", {
            "textDocument": {"uri": uri, "version": 2},
            "contentChanges": [{
                "text": '::routine hello\n  say "hello"\n',
            }],
        })
        lsp.wait_notification("textDocument/publishDiagnostics", uri)

        lsp.notify("textDocument/didSave", {"textDocument": {"uri": uri}})
        msg = lsp.wait_notification("textDocument/publishDiagnostics", uri)
        assert not any(
            d.get("source") == "oorexx"
            for d in msg["params"]["diagnostics"]
        )
        assert not any(
            d.get("source") == "rexx-lsp"
            for d in msg["params"]["diagnostics"]
        )
    finally:
        lsp.close()


def test_incremental_ranged_changes_and_versions(server, tmp_path):
    """Ranged edits (including UTF-16 positions) keep tree and source aligned."""
    uri = _uri(tmp_path)
    source = "say '😀'\\nsay 'old'\\n"

    server.request("initialize", {
        "processId": os.getpid(), "rootUri": None, "capabilities": {},
    })
    server.notify("initialized", {})
    server.notify("textDocument/didOpen", {
        "textDocument": {
            "uri": uri, "languageId": "rexx", "version": 1,
            "text": source,
        }
    })
    opened = server.wait_notification("textDocument/publishDiagnostics", uri)
    assert opened["params"]["version"] == 1
    assert opened["params"]["diagnostics"] == []

    # The second edit is expressed against the document after the first edit.
    # The emoji occupies two UTF-16 code units but four UTF-8 bytes.
    server.notify("textDocument/didChange", {
        "textDocument": {"uri": uri, "version": 2},
        "contentChanges": [
            {
                "range": {
                    "start": {"line": 1, "character": 5},
                    "end": {"line": 1, "character": 8},
                },
                "text": "new",
            },
            {
                "range": {
                    "start": {"line": 0, "character": 5},
                    "end": {"line": 0, "character": 7},
                },
                "text": "ok",
            },
        ],
    })
    changed = server.wait_notification("textDocument/publishDiagnostics", uri)
    assert changed["params"]["version"] == 2
    assert changed["params"]["diagnostics"] == []

    # Full-document changes remain valid even when incremental sync is used.
    server.notify("textDocument/didChange", {
        "textDocument": {"uri": uri, "version": 3},
        "contentChanges": [{"text": "if then\\n"}],
    })
    replaced = server.wait_notification(
        "textDocument/publishDiagnostics", uri
    )
    assert replaced["params"]["version"] == 3
    assert replaced["params"]["diagnostics"]

    server.notify("textDocument/didClose", {"textDocument": {"uri": uri}})
    closed = server.wait_notification("textDocument/publishDiagnostics", uri)
    assert closed["params"]["diagnostics"] == []


def test_cross_file_definition(server, tmp_path):
    library_uri = (tmp_path / "library.rexx").as_uri()
    caller_uri = (tmp_path / "caller.rexx").as_uri()

    library_source = (
        "::routine shared\n"
        "  return 1\n"
    )
    caller_source = (
        "::routine caller\n"
        "  call shared\n"
    )

    (tmp_path / "library.rexx").write_text(
        library_source, encoding="utf-8"
    )
    (tmp_path / "caller.rexx").write_text(
        caller_source, encoding="utf-8"
    )

    server.request("initialize", {
        "processId": os.getpid(),
        "rootUri": tmp_path.as_uri(),
        "capabilities": {},
    })
    server.notify("initialized", {})

    server.notify("textDocument/didOpen", {
        "textDocument": {
            "uri": caller_uri,
            "languageId": "rexx",
            "version": 1,
            "text": caller_source,
        }
    })
    server.wait_notification("textDocument/publishDiagnostics", caller_uri)

    result = server.request("textDocument/definition", {
        "textDocument": {"uri": caller_uri},
        "position": {
            "line": 1,
            "character": caller_source.splitlines()[1].index("shared"),
        },
    })

    assert result, "expected a cross-file definition"
    assert len(result) == 1
    assert result[0]["uri"] == library_uri
    assert result[0]["range"]["start"] == {
        "line": 0,
        "character": 10,
    }


def test_cross_file_references(server, tmp_path):
    library_uri = (tmp_path / "library.rexx").as_uri()
    caller_uri = (tmp_path / "caller.rexx").as_uri()

    library_source = (
        "::routine shared\n"
        "  return 1\n"
    )
    caller_source = (
        "::routine caller\n"
        "  call shared\n"
    )

    (tmp_path / "library.rexx").write_text(
        library_source, encoding="utf-8"
    )
    (tmp_path / "caller.rexx").write_text(
        caller_source, encoding="utf-8"
    )

    server.request("initialize", {
        "processId": os.getpid(),
        "rootUri": tmp_path.as_uri(),
        "capabilities": {},
    })
    server.notify("initialized", {})

    server.notify("textDocument/didOpen", {
        "textDocument": {
            "uri": caller_uri,
            "languageId": "rexx",
            "version": 1,
            "text": caller_source,
        }
    })
    server.wait_notification("textDocument/publishDiagnostics", caller_uri)

    result = server.request("textDocument/references", {
        "textDocument": {"uri": caller_uri},
        "position": {
            "line": 1,
            "character": caller_source.splitlines()[1].index("shared"),
        },
        "context": {"includeDeclaration": True},
    })

    assert result, "expected cross-file references"

    locations = {
        (item["uri"], item["range"]["start"]["line"],
         item["range"]["start"]["character"])
        for item in result
    }

    assert (library_uri, 0, 10) in locations
    assert (caller_uri, 1, 7) in locations


def test_cross_file_rename(server, tmp_path):
    library_uri = (tmp_path / "library.rexx").as_uri()
    caller_uri = (tmp_path / "caller.rexx").as_uri()

    library_source = (
        "::routine shared\n"
        "  return 1\n"
    )
    caller_source = (
        "::routine caller\n"
        "  call shared\n"
    )

    (tmp_path / "library.rexx").write_text(
        library_source, encoding="utf-8"
    )
    (tmp_path / "caller.rexx").write_text(
        caller_source, encoding="utf-8"
    )

    server.request("initialize", {
        "processId": os.getpid(),
        "rootUri": tmp_path.as_uri(),
        "capabilities": {},
    })
    server.notify("initialized", {})

    server.notify("textDocument/didOpen", {
        "textDocument": {
            "uri": caller_uri,
            "languageId": "rexx",
            "version": 1,
            "text": caller_source,
        }
    })
    server.wait_notification("textDocument/publishDiagnostics", caller_uri)

    result = server.request("textDocument/rename", {
        "textDocument": {"uri": caller_uri},
        "position": {
            "line": 1,
            "character": caller_source.splitlines()[1].index("shared"),
        },
        "newName": "renamed",
    })

    assert result
    changes = result["changes"]

    assert library_uri in changes
    assert caller_uri in changes

    library_edits = changes[library_uri]
    caller_edits = changes[caller_uri]

    assert len(library_edits) == 1
    assert library_edits[0]["newText"] == "renamed"
    assert library_edits[0]["range"]["start"] == {
        "line": 0,
        "character": 10,
    }

    assert len(caller_edits) == 1
    assert caller_edits[0]["newText"] == "renamed"
    assert caller_edits[0]["range"]["start"] == {
        "line": 1,
        "character": 7,
    }


def test_workspace_symbols(server, tmp_path):
    library_uri = (tmp_path / "library.rexx").as_uri()
    caller_uri = (tmp_path / "caller.rexx").as_uri()

    library_source = (
        "::class Account\n"
        "::method calculate\n"
        "::routine calculate_helper\n"
    )
    caller_source = (
        "::routine caller\n"
        "  call calculate_helper\n"
    )

    (tmp_path / "library.rexx").write_text(
        library_source, encoding="utf-8"
    )
    (tmp_path / "caller.rexx").write_text(
        caller_source, encoding="utf-8"
    )

    server.request("initialize", {
        "processId": os.getpid(),
        "rootUri": tmp_path.as_uri(),
        "capabilities": {},
    })
    server.notify("initialized", {})

    result = server.request("workspace/symbol", {
        "query": "CALCULATE",
    })

    assert len(result) == 2
    assert {item["name"] for item in result} == {
        "calculate",
        "calculate_helper",
    }

    method = next(
        item for item in result
        if item["name"] == "calculate"
    )
    assert method["kind"] == 6  # Method
    assert method["containerName"] == "Account"
    assert method["location"]["uri"] == library_uri
    assert method["location"]["range"]["start"] == {
        "line": 1,
        "character": 9,
    }

    routine = next(
        item for item in result
        if item["name"] == "calculate_helper"
    )
    assert routine["kind"] == 12  # Function
    assert routine["location"]["uri"] == library_uri


def test_workspace_symbols_empty_query(server, tmp_path):
    source_uri = (tmp_path / "library.rexx").as_uri()
    source = (
        "::class Account\n"
        "::method calculate\n"
        "::routine helper\n"
    )
    (tmp_path / "library.rexx").write_text(
        source, encoding="utf-8"
    )

    server.request("initialize", {
        "processId": os.getpid(),
        "rootUri": tmp_path.as_uri(),
        "capabilities": {},
    })
    server.notify("initialized", {})

    result = server.request("workspace/symbol", {"query": ""})

    assert {item["name"] for item in result} == {
        "Account",
        "calculate",
        "helper",
    }
    assert all(
        item["location"]["uri"] == source_uri
        for item in result
    )


def test_workspace_symbols_include_duplicate_names(server, tmp_path):
    first_uri = (tmp_path / "first.rexx").as_uri()
    second_uri = (tmp_path / "second.rexx").as_uri()

    (tmp_path / "first.rexx").write_text(
        "::routine calculate\n", encoding="utf-8"
    )
    (tmp_path / "second.rexx").write_text(
        "::routine calculate\n", encoding="utf-8"
    )

    server.request("initialize", {
        "processId": os.getpid(),
        "rootUri": tmp_path.as_uri(),
        "capabilities": {},
    })
    server.notify("initialized", {})

    result = server.request(
        "workspace/symbol",
        {"query": "calculate"},
    )

    assert len(result) == 2
    assert {item["name"] for item in result} == {"calculate"}
    assert {
        item["location"]["uri"] for item in result
    } == {first_uri, second_uri}
