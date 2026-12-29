#!/usr/bin/env bash
# In a temporary build directory, stage only the exact license and compiler files needed by the 87f4447 kit.
set -euo pipefail
umask 077
scratch=/opt/zhan-history/site-09
kit=$scratch/zhan-v9-d904ce1/zhan-local
for file in backend/{core-rust/target/release/console-core,genkernel-rust/target/release/genkernel,runtime-rust/target/release/gen-runtime}; do
    mkdir -p "$(dirname "$file")"
    cp "$kit/$file" "$file"
done
mv node_modules build-deps
trap 'mv node_modules package-deps; mv build-deps node_modules' EXIT
mkdir node_modules
deps=(react/{package.json,LICENSE} react-dom/{package.json,LICENSE} scheduler/{package.json,LICENSE} vite/{package.json,LICENSE.md} rolldown/{package.json,LICENSE} typescript/{package.json,lib/typescript.js,LICENSE.txt,ThirdPartyNoticeText.txt})
(cd build-deps && cp --parents "${deps[@]}" ../node_modules)
python -B scripts/zhan_local_kit.py --root . --output "$1"
