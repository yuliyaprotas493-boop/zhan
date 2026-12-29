set -eu
export RUN=${1:?private fresh test output folder}
mkdir -p "$RUN"
python scripts/structural_gate.py backend/stage_e/{decision_costs,test_decision_costs,test_cost_discussion}.py docs/batch3/round18/decision.py
python -m unittest -v stage_e.test_cost_discussion stage_e.test_decision_costs
node src/stage-e-genui/testWhatIf.ts
node src/stage-e-genui/testMaterialArchive.ts
python -B docs/batch3/round18-editor/check.py
python -B docs/batch3/round18-editor/check_archive.py
bash docs/batch3/round17/regression.sh "$RUN/previous"
