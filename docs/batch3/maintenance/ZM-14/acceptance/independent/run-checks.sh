#!/usr/bin/env bash
set -eo pipefail
umask 077
here=/workspace/scratch/zm14-independent
repo=/opt/zhan-history/site-11
cd "$here"
[[ "$1" =~ ^[a-f0-9]{8,40}$ ]]
revision="$(nice -n 8 git -C "$repo" rev-parse --verify "$1^{commit}")"
export GIT_OPTIONAL_LOCKS=0
require_clean_code () {
    nice -n 8 git -C "$repo" diff --quiet --no-ext-diff --no-textconv "$revision" -- backend scripts/zhan_project.py
}
require_clean_code
source /workspace/scratch/envz
cd "$here"
export TMPDIR="$here" TEMP="$here" TMP="$here" PYTHONPATH="$repo/backend" PYTHONDONTWRITEBYTECODE=1
echo "Candidate $revision"
date -u
python3 --version
sha256sum CRITERIA.md independent.py extension.py
rc=0
nice -n 8 python3 -B independent.py || rc=1
nice -n 8 python3 -B extension.py || rc=1
require_clean_code
date -u
exit "$rc"
