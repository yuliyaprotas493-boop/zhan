set -eu
out=${1:?provide a private evidence folder}
mkdir -p "$out"
export CHROMIUM_PATH=${CHROMIUM_PATH:-/usr/bin/chromium}
python scripts/structural_gate.py backend/stage_e/{project_queue,auto_flow,project_intent,project_jobs,project_routes,project_server,project_verification,project_acceptance,request_identity,local_review,local_project,orchestrator,test_project_queue,test_handover_blackbox}.py docs/batch3/round14/{browser,verify}.py
python -m unittest -v stage_e.test_project_queue stage_e.test_handover_blackbox
python docs/batch3/round14/verify.py
python -B docs/batch3/round13-scale/check_bounds.py
python -B docs/batch3/round14-scale/audit.py docs/batch3/round14-scale/raw.jsonl
for n in 13 14; do
  dir=docs/batch3/round$n-scale
  script=report
  if [ "$n" = 14 ]; then script=compare; fi
  python -B "$dir/$script.py" "$dir/raw.jsonl" > "$out/$n.csv"
  diff -u "$dir/summary.csv" "$out/$n.csv"
done
