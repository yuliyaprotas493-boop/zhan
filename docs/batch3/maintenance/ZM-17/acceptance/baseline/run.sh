#!/bin/bash
set -e
umask 077
root="$(cd "$(dirname "$0")" && pwd)"
cd /opt/zhan-history/site-11
source /workspace/scratch/envz
export PYTHONPATH="$PWD/scripts:$PWD/backend"
mkdir -p "$root/tmp"
export TMPDIR="$root/tmp" TMP="$root/tmp" TEMP="$root/tmp" HOME="$root/tmp"
exec nice -n 9 python -B /opt/zhan-history/site-09/childwatch.py python -B "$root/route.py" "$@"
