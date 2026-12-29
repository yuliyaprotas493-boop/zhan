set -eu
out=${1:?use a fresh private output directory}
mkdir -p "$out"
export CHROMIUM_PATH=${CHROMIUM_PATH:-/usr/bin/chromium}
npx tsc --noEmit
npx vite build --config vite.stage-e-genui.config.ts
python scripts/context_compiler.py check
python scripts/structural_gate.py backend/stage_e/{deliberations,deliberation_advice,office,project_routes,project_server,test_deliberation_advice,test_discussion_journal,test_deliberation_blackbox}.py backend/verification/review_sources.py backend/orca/decision_record.py scripts/{test_zhan_local_kit,zhan_local_kit}.py docs/batch3/{round12-kit/start,round13/browser}.py
python -m unittest -v stage_e.test_discussion_journal stage_e.test_deliberation_advice stage_e.test_deliberation_blackbox stage_e.test_browser_launch verification.test_review_packet verification.test_batch2_d_verification
(cd backend/orca && python -m unittest -v decision_record_test test_decision_partitions)
python -u docs/batch3/round13/browser.py "$out/decision"
python docs/batch3/round12/verify.py
python scripts/test_zhan_local_kit.py --root "$PWD"
bash docs/batch3/round11/regression.sh "$out/office"
