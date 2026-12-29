set -eu
export RUN=${1:?fresh output path}
mkdir -p "$RUN"
python scripts/structural_gate.py backend/stage_e/{project_acceptance,views,member_activity,test_member_activity,test_order_progress}.py docs/batch3/round{19/bridge,19/browser,20/browser}.py
node src/stage-e-genui/testOrderProgress.ts
node src/stage-e-genui/testQuoteProof.ts
python -B -m unittest -v stage_e.test_order_progress
bash docs/batch3/round18/regression.sh "$RUN/previous"
