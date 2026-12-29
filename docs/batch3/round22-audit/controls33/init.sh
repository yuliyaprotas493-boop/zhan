set -eu
git clone -q --shared -n /opt/zhan-history/site-03 base
cd base
git update-ref --no-deref HEAD "$(git rev-parse 87f4447)"
git restore --source HEAD --staged --worktree src scripts/web-distribution.mjs scripts/zhan_local_kit.py tsconfig.json package.json package-lock.json vite.config.ts vite.stage-e-genui.config.ts stage-e-genui.html
cp -al /opt/zhan-history/site-11/node_modules .
for f in backend/{core-rust/target/release/console-core,genkernel-rust/target/release/genkernel,runtime-rust/target/release/gen-runtime}; do mkdir -p "$(dirname $f)"; cp "$K/$f" "$f"; done
