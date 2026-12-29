#!/usr/bin/env bash
set -euo pipefail

ROOT="$(git rev-parse --show-toplevel 2>/dev/null)" || {
  echo "Run this script from inside the rexx-lsp repository." >&2
  exit 1
}
cd "$ROOT"

EXPECTED="705341f"
ACTUAL="$(git rev-parse --short HEAD)"
if [[ "$ACTUAL" != "$EXPECTED" ]]; then
  echo "Expected HEAD $EXPECTED; found $ACTUAL. Check out the Phase 4 branch at the Unit 5 commit first." >&2
  exit 1
fi

DIRTY="$(git status --porcelain -- . \
  ':(exclude)apply-phase-4-unit-6.sh' \
  ':(exclude)phase-4-unit-6.patch')"
if [[ -n "$DIRTY" ]]; then
  echo "Working tree has other changes; commit or stash them first:" >&2
  printf '%s\n' "$DIRTY" >&2
  exit 1
fi

PATCH="$ROOT/phase-4-unit-6.patch"
if [[ ! -f "$PATCH" ]]; then
  echo "Missing $PATCH" >&2
  exit 1
fi

git apply --check "$PATCH"
git apply "$PATCH"

python -m py_compile rexx_lsp/*.py tests/test_semantic_tokens.py tests/test_server_e2e.py

pytest -q tests/test_semantic_tokens.py tests/test_server_e2e.py
pytest -q

echo "Unit 6 patch applied and all tests passed. Review the diff before committing."
