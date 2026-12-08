#!/usr/bin/env bash
set -eu
# The approved statement must be stored outside the candidate's control.
if [ "$#" -lt 1 ]; then
  printf '%s\n' '{"status":"FAIL","reason":"usage: run_lean.sh TASK_ID [APPROVED_STATEMENT] [TIMEOUT_SECONDS]"}'
  exit 1
fi
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"
exec python -m scripts.verifier "$1" --statement "${2:-results/formalizations/$1.lean}" --timeout "${3:-300}"
