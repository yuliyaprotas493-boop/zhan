#!/bin/bash
# Run only in a writable, disposable copy of this evidence directory.
set -eu
umask 077
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$1" && pwd)
app=$(realpath "$2")
case "$3" in
  baseline) rev=43592b83a822a32333cc0d439b438cd15027587e; digest=a9f45a77fe67c71293298d5a204b6e00103db61cf99f9a3b5f4b84214a15257f;;
  candidate|stale|interrupted) rev=f2b2b03e5c0493195a7198929e069bdb9d0665dd; digest=c9358718e4f95fa5904f84568500c247a352c3b091d1eea3ba49f73c9f312396;;
  *) exit 2;;
esac
[[ "$4" == new || "$4" == existing ]]
[[ "$5" =~ ^[a-z0-9-]{1,21}$ ]]
cd "$here"
test ! -e "${rev:0:8}/$5.json"
test -x "$app"
(cd "$repo" && sha256sum -c "$here/helpers.sha256")
sha256sum -c frozen.sha256
export PYTHONDONTWRITEBYTECODE=1 STAGE_E_MODEL_ALLOW_PAID=0 STAGE_E_MODEL_ROUTE_FILE=''
export PYTHONPATH="$repo/scripts"
export TMPDIR="$here/tmp" HOME="$here/tmp"
mkdir -p "$TMPDIR" "${rev:0:8}"
exec nice -n 7 python3 -B childwatch.py python3 -B run.py "$app" "$3" "$4" "$5" --revision "$rev" --sha256 "$digest"
