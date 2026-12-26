# SPDX-License-Identifier: GPL-3.0-or-later
"""
grammar.py — locate (or build) and load the rexx tree-sitter grammar.

The server and the editor deliberately share one compiled grammar:

1. ``$REXX_TS_GRAMMAR`` — explicit override, highest priority;
2. ``<this repo>/rexx.so`` — local override for this split repo;
3. ``../tree-sitter-rexx/rexx.so`` — sibling grammar checkout;
4. ``~/.emacs.d/tree-sitter/rexx.so`` — where Emacs treesit looks by
   default;
5. ``~/.tree-sitter/rexx.so`` — other common treesit directories;
6. build on demand into ``$XDG_CACHE_HOME/rexx-lsp/rexx.so`` from
   either ``<this repo>/src`` or ``../tree-sitter-rexx/src``.

Loading works with any py-tree-sitter release: a PyCapsule is handed
to ``tree_sitter.Language`` on 0.25+ (raw ``int`` pointers are
deprecated there), with an int fallback for older bindings.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import warnings
from pathlib import Path

from tree_sitter import Language

LANG_NAME = "rexx"

_CACHE_DIR = Path(
    os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")
) / "rexx-lsp"


class GrammarNotFoundError(RuntimeError):
    """Raised when no compiled grammar can be found or built."""


def _candidate_paths() -> list[Path]:
    candidates: list[Path] = []
    env = os.environ.get("REXX_TS_GRAMMAR")
    if env:
        candidates.append(Path(env))
    repo_root = Path(__file__).resolve().parents[1]
    candidates.append(repo_root / "rexx.so")
    candidates.append(repo_root.parent / "tree-sitter-rexx" / "rexx.so")
    home = Path.home()
    candidates.append(home / ".emacs.d" / "tree-sitter" / "rexx.so")
    candidates.append(home / ".tree-sitter" / "rexx.so")
    candidates.append(_CACHE_DIR / "rexx.so")
    return candidates


def _src_dir() -> Path | None:
    repo_root = Path(__file__).resolve().parents[1]
    for src in (repo_root / "src", repo_root.parent / "tree-sitter-rexx" / "src"):
        if (src / "parser.c").exists():
            return src
    return None


def build_library(dest: Path, src_dir: Path) -> Path:
    """Compile parser.c + scanner.c into a shared library at *dest*.

    This mirrors exactly what ``tree-sitter build`` and Emacs's
    ``treesit-install-language-grammar`` do.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "cc", "-O2", "-fPIC", "-shared",
        str(src_dir / "parser.c"),
        str(src_dir / "scanner.c"),
        "-I", str(src_dir),
        "-o", str(dest),
    ]
    subprocess.run(cmd, check=True)
    return dest


def ensure_library() -> Path:
    """Return a path to a loadable rexx grammar library."""
    for candidate in _candidate_paths():
        if candidate.is_file():
            return candidate

    src = _src_dir()
    if src is not None:
        try:
            return build_library(_CACHE_DIR / "rexx.so", src)
        except (OSError, subprocess.CalledProcessError) as exc:  # no cc?
            raise GrammarNotFoundError(
                "no prebuilt rexx.so found and building from src/ "
                f"failed: {exc}"
            ) from exc

    raise GrammarNotFoundError(
        "could not locate a compiled rexx grammar: set $REXX_TS_GRAMMAR "
        "or run `make build` in the tree-sitter-rexx repository"
    )


_cached_language: Language | None = None


def load_language() -> Language:
    """Load the rexx tree-sitter language from the shared library.

    Result is cached: repeated loads return the same Language object.
    """
    global _cached_language
    if _cached_language is not None:
        return _cached_language
    lib_path = ensure_library()
    lib = ctypes.cdll.LoadLibrary(str(lib_path))
    fn = getattr(lib, f"tree_sitter_{LANG_NAME}")
    fn.restype = ctypes.c_void_p
    ptr = fn()
    if not ptr:
        raise GrammarNotFoundError(
            f"{lib_path}: tree_sitter_{LANG_NAME} returned NULL"
        )

    # py-tree-sitter >= 0.25 wants a PyCapsule named "tree_sitter.Language";
    # older releases take the raw pointer.  Try the capsule first so the
    # deprecation warning (and future removal) of the int path is avoided.
    try:
        pythonapi = ctypes.pythonapi
        pythonapi.PyCapsule_New.restype = ctypes.py_object
        pythonapi.PyCapsule_New.argtypes = (
            ctypes.c_void_p, ctypes.c_char_p, ctypes.c_void_p,
        )
        capsule = pythonapi.PyCapsule_New(ptr, b"tree_sitter.Language", None)
        _cached_language = Language(capsule)
        return _cached_language
    except (TypeError, AttributeError):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            _cached_language = Language(ptr)
            return _cached_language
