# SPDX-License-Identifier: GPL-3.0-or-later
"""Optional ooRexx syntax check using the ooRexx compiler."""

from __future__ import annotations

import logging
import re
import subprocess
import tempfile
from pathlib import Path

logger = logging.getLogger(__name__)

LINE_RE = re.compile(r"\bline\s+(\d+)\b", re.IGNORECASE)
ERR_RE = re.compile(r"\berror\b", re.IGNORECASE)
OO_REXX_MARK_RE = re.compile(r"^\s*::\w", re.MULTILINE)

DEFAULT_TIMEOUT = 20


def is_oo_rexx(text: str) -> bool:
    """Return whether source contains an ooRexx directive."""
    return bool(OO_REXX_MARK_RE.search(text))


def parse_output(output: str) -> list[tuple[int, str]]:
    """Extract (1-based line number, message) pairs from rexxc output."""
    found: list[tuple[int, str]] = []

    for raw in output.splitlines():
        raw = raw.strip()
        if not ERR_RE.search(raw):
            continue

        line = LINE_RE.search(raw)
        if line:
            found.append((int(line.group(1)), raw))

    return found


def run_check(
    text: str,
    oorexx_path: str = "rexxc",
    timeout: int = DEFAULT_TIMEOUT,
) -> list[tuple[int, str]]:
    """Run the ooRexx compiler in syntax-check mode on a temporary file.

    Empty and non-ooRexx source are skipped. Interpreter failures are
    logged rather than converted into editor diagnostics.
    """
    if not text.strip() or not is_oo_rexx(text):
        return []

    tmp_path: Path | None = None

    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            suffix=".rex",
            encoding="utf-8",
            delete=False,
        ) as tmp:
            tmp.write(text)
            tmp_path = Path(tmp.name)

        proc = subprocess.run(
            [oorexx_path, str(tmp_path), "-s"],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )

        output = proc.stderr + "\n" + proc.stdout
        diagnostics = parse_output(output)

        if proc.returncode != 0 and not diagnostics:
            logger.warning(
                "ooRexx compiler exited with status %d but produced "
                "no parseable diagnostics: %s",
                proc.returncode,
                output.strip(),
            )

        return diagnostics

    except FileNotFoundError:
        logger.warning("ooRexx compiler not found: %s", oorexx_path)
        return []
    except subprocess.TimeoutExpired:
        logger.warning(
            "ooRexx syntax check timed out after %s seconds",
            timeout,
        )
        return []
    except OSError:
        logger.exception("Could not run ooRexx compiler: %s", oorexx_path)
        return []
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
