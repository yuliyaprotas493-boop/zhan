#!/bin/bash
set -eu
umask 077
here=$(cd "$(dirname "$0")" && pwd)
export TMPDIR=$(mktemp -d "$here/../private/isolated.XXXXXXXX")
export PYTHONPATH="$PWD/backend" PYTHONDONTWRITEBYTECODE=1 STAGE_E_MODEL_ALLOW_PAID=0 STAGE_E_MODEL_ROUTE_FILE="" GIT_OPTIONAL_LOCKS=0
git diff 19a8a6ea -- backend/stage_e | sha256sum
nice -n 12 python -B "$here/baseline.py" "$@"
