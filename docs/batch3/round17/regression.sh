set -eu
export RUN=${1:?use a private, fresh output directory}
mkdir -p "$RUN"
python scripts/structural_gate.py backend/stage_e/{costs,project_sources,test_costs,test_costs_blackbox}.py backend/verification/{review_costs,test_review_costs,review_packet}.py scripts/test_zhan_cost_kit.py docs/batch3/round17/browser.py
python scripts/structural_gate.py backend/stage_e/continuity/{trial,test_trial,measured,test_measured,verify}.py docs/batch3/round17/verify.py
python docs/batch3/round17/verify.py
python -m unittest -v stage_e.continuity.test_measured stage_e.continuity.test_trial stage_e.continuity.test_continuity
python -m unittest -v stage_e.test_costs stage_e.test_costs_blackbox verification.test_review_costs
python scripts/test_zhan_cost_kit.py --root "$PWD"
bash docs/batch3/round16/regression.sh "$RUN/previous"
