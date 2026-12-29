#!/usr/bin/env bash
set -euo pipefail
D="$(cd "$(dirname "$0")" && pwd)"
S=/opt/zhan-history/site-09
T=$S/independent37
K=$S/zhan-v9-96aef4d/zhan-local
umask 077
mkdir -p "$T"
export TMPDIR=$T
cd "$T"
git clone -q --shared -n "$D/../../.." base
cd base
git update-ref --no-deref HEAD 87f44477a7b50bc913c79439b01b572b52e7801b
git restore --source HEAD --staged --worktree src scripts/web-distribution.mjs scripts/zhan_local_kit.py tsconfig.json package.json package-lock.json vite.config.ts vite.stage-e-genui.config.ts stage-e-genui.html
cp -a /opt/zhan-history/site-11/node_modules .
for f in backend/{core-rust/target/release/console-core,genkernel-rust/target/release/genkernel,runtime-rust/target/release/gen-runtime}; do
    mkdir -p "$(dirname "$f")"
    cp "$K/$f" "$f"
done
git diff --exit-code
git rev-parse HEAD
node_modules/.bin/tsc --version
node_modules/.bin/tsc --noEmit -p tsconfig.json
echo 'TypeScript PASS'
node_modules/.bin/vite build --config vite.stage-e-genui.config.ts
python -B scripts/zhan_local_kit.py --root . --output "$T/original.zip"
cd "$T"
unzip -q original.zip
chromium --version
