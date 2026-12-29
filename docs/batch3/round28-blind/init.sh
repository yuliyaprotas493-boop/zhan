#!/usr/bin/env bash
set -euo pipefail
D="$(cd "$(dirname "$0")" && pwd)"
T="$D/.isolated"
umask 077
mkdir "$T"
export TMPDIR=$T
cd "$T"
git clone -q --shared -n "$D/../../.." base
cd base
git update-ref --no-deref HEAD 87f44477a7b50bc913c79439b01b572b52e7801b
git restore --source HEAD --staged --worktree src scripts/web-distribution.mjs scripts/zhan_local_kit.py tsconfig.json package.json package-lock.json vite.config.ts vite.stage-e-genui.config.ts stage-e-genui.html
mkdir node_modules
ln -s /opt/zhan-history/site-11/node_modules/{.bin,*} node_modules/
git diff --exit-code
git rev-parse HEAD
node_modules/.bin/tsc --version
node_modules/.bin/tsc --noEmit -p tsconfig.json
echo 'TypeScript PASS'
node_modules/.bin/vite build --config vite.stage-e-genui.config.ts
chromium --version
bash "$D/pack.sh" "$T/original.zip"
cd "$T"
unzip -q original.zip
cd "$D"
python -B -c 'from package28 import D,BASE,package;package(D/".isolated/original.zip",BASE)'
