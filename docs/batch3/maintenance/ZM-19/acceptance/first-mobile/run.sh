#!/bin/bash
# Call from the QA directory, giving the external child reaper followed by the package and run arguments.
set -eu
umask 077
base="$(cd "$(dirname "$0")" && pwd)"
export HOME="$base/.." TMPDIR="$base/.."
watch="$1"
shift
exec taskset --cpu-list 4 nice -n 12 python3 -B "$watch" python3 -IB "$base/scripts/receive.py" "$@"
