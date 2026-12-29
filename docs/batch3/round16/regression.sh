set -eu
export RUN=${1:?private evidence folder}
export CHROMIUM_PATH=${CHROMIUM_PATH:-/usr/bin/chromium}
mkdir -p "$RUN"
python scripts/structural_gate.py backend/stage_e/{deliberations,test_reminder_blackbox}.py docs/batch3/round16/browser.py scripts/test_zhan_local_kit.py
python -m unittest -v stage_e.test_reminder_blackbox
python scripts/test_zhan_trial_inputs.py --root "$PWD"
bash docs/batch3/round13/regression.sh "$RUN/full"
bash docs/batch3/round14/regression.sh "$RUN/flow"
