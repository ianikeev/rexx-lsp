# SPDX-License-Identifier: GPL-3.0-or-later
"""ooRexx compiler adapter tests."""

from __future__ import annotations

import shutil
import subprocess

import pytest

from rexx_lsp.oorexx import is_oo_rexx, parse_output, run_check


OO_SOURCE = '::routine hello\n    say "hello"\n'
CLASSIC_SOURCE = 'say "hello"\n'

SAMPLE_OUTPUT = """\
         1 *-* ::routine
Error 19 running /tmp/test.rex line 1: String or symbol expected.
Error 19.903: String or symbol expected after ::ROUTINE keyword.
"""


def test_is_oo_rexx():
    assert is_oo_rexx(OO_SOURCE)
    assert is_oo_rexx("  ::class Example\n")
    assert not is_oo_rexx(CLASSIC_SOURCE)
    assert not is_oo_rexx("")


def test_parse_output():
    assert parse_output(SAMPLE_OUTPUT) == [
        (
            1,
            "Error 19 running /tmp/test.rex line 1: "
            "String or symbol expected.",
        )
    ]


def test_parse_output_ignores_unrelated_lines():
    assert parse_output("compiler started\ncompilation complete\n") == []


def test_run_check_skips_classic_source(monkeypatch):
    def unexpected_run(*args, **kwargs):
        raise AssertionError("compiler should not run")

    monkeypatch.setattr(subprocess, "run", unexpected_run)
    assert run_check(CLASSIC_SOURCE) == []


def test_run_check_skips_empty_source(monkeypatch):
    def unexpected_run(*args, **kwargs):
        raise AssertionError("compiler should not run")

    monkeypatch.setattr(subprocess, "run", unexpected_run)
    assert run_check(" \n\t") == []


def test_run_check_invokes_compiler_and_cleans_temp_file(
    monkeypatch,
):
    observed = {}

    def fake_run(command, **kwargs):
        observed["command"] = command
        observed["kwargs"] = kwargs
        observed["source"] = open(command[1], encoding="utf-8").read()
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)

    assert run_check(OO_SOURCE, oorexx_path="/usr/local/bin/rexxc") == []

    command = observed["command"]
    assert command[0] == "/usr/local/bin/rexxc"
    assert command[1].endswith(".rex")
    assert command[2] == "-s"
    assert observed["source"] == OO_SOURCE
    assert observed["kwargs"]["capture_output"] is True
    assert observed["kwargs"]["text"] is True
    assert observed["kwargs"]["timeout"] == 20

    from pathlib import Path
    assert not Path(command[1]).exists()


def test_run_check_returns_compiler_diagnostics(monkeypatch):
    def fake_run(command, **kwargs):
        return subprocess.CompletedProcess(
            command, 237, SAMPLE_OUTPUT, ""
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    found = run_check(OO_SOURCE)
    assert len(found) == 1
    assert found[0][0] == 1
    assert "String or symbol expected" in found[0][1]


def test_run_check_logs_unparseable_failure(monkeypatch, caplog):
    def fake_run(command, **kwargs):
        return subprocess.CompletedProcess(
            command, 1, "unexpected compiler failure", ""
        )

    monkeypatch.setattr(subprocess, "run", fake_run)

    assert run_check(OO_SOURCE) == []
    assert "no parseable diagnostics" in caplog.text


def test_run_check_handles_missing_compiler(monkeypatch, caplog):
    def fake_run(*args, **kwargs):
        raise FileNotFoundError

    monkeypatch.setattr(subprocess, "run", fake_run)

    assert run_check(OO_SOURCE) == []
    assert "ooRexx compiler not found" in caplog.text


def test_run_check_handles_timeout(monkeypatch, caplog):
    def fake_run(command, **kwargs):
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    monkeypatch.setattr(subprocess, "run", fake_run)

    assert run_check(OO_SOURCE) == []
    assert "timed out" in caplog.text


oorexx_available = shutil.which("rexxc") is not None


@pytest.mark.skipif(
    not oorexx_available,
    reason="rexxc not on PATH",
)
def test_run_check_real_valid_source():
    assert run_check(OO_SOURCE) == []


@pytest.mark.skipif(
    not oorexx_available,
    reason="rexxc not on PATH",
)
def test_run_check_real_invalid_source():
    found = run_check("::routine\n    say 'invalid'\n")
    assert found
    assert all(line >= 1 for line, _ in found)
