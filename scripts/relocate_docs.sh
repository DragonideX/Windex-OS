#!/usr/bin/env bash
# Relocates the frozen v1.0.0 documentation into the canonical docs/ directory.
# Run from the repository root on a dedicated feature branch.
set -euo pipefail

mkdir -p docs
for f in ARCHITECTURE.md contracts.md DEVELOPMENT_RULES.md REPOSITORY_STRUCTURE.md IMPLEMENTATION_SEQUENCE.md; do
  if [ -f "$f" ] && [ ! -e "docs/$f" ]; then
    git mv "$f" "docs/$f"
  elif [ -e "docs/$f" ]; then
    echo "already present: docs/$f"
  else
    echo "missing: $f" >&2
  fi
done
git status --short
