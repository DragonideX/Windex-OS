#!/usr/bin/env bash
# Moves the three frozen v1.0.0 docs from the repo root into docs/.
# Pure `git mv`: no content changes. Run on a dedicated branch, e.g. agent-01/repo-structure.
set -euo pipefail

mkdir -p docs
for f in ARCHITECTURE.md contracts.md DEVELOPMENT_RULES.md; do
  if [ -f "$f" ] && [ ! -e "docs/$f" ]; then
    git mv "$f" "docs/$f"
  elif [ -e "docs/$f" ]; then
    echo "skip: docs/$f already exists"
  else
    echo "missing: $f not found at repo root" >&2
  fi
done
git status --short
