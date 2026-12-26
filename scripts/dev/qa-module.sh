#!/usr/bin/env bash
# Run a module of the test tooling from this checkout: scripts/dev/qa-module.sh MODULE [ARGS...]
# The wheel ships only src/decoy, so `scripts.*` imports only from the checkout root. PY names
# the interpreter. Relative paths in ARGS are read from the checkout root.
set -euo pipefail
: "${PY:?set PY to the python interpreter to use}"
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
exec "$PY" -m "$@"
