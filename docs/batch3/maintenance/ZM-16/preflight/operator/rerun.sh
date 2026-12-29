#!/bin/bash
set +e
cd /opt/zhan-history/site-11 || exit 1
printf 'RERUN of prior terminal-only checks; expected commit f8aff785b73ae9bdb9d6e6f9e7421ada5cb565ff\n'
printf '$ git rev-parse HEAD\n'
git rev-parse HEAD
printf 'exit status: %s\n' "$?"
printf '$ TMPDIR=/workspace/scratch/zm16-reason-qa/tmp PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=backend python3 -m unittest stage_e.test_inference_stop_reasons verification.test_review_materials verification.test_engineering_judgement verification.test_complete_context -q\n'
TMPDIR=/workspace/scratch/zm16-reason-qa/tmp PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=backend python3 -m unittest stage_e.test_inference_stop_reasons verification.test_review_materials verification.test_engineering_judgement verification.test_complete_context -q
status=$?
printf 'test exit status: %s\n' "$status"
[ "$status" -eq 0 ] || exit "$status"
for f in backend/stage_e/offline_inference.py backend/verification/engineering_judgement.py backend/verification/project_review.py backend/verification/review_addendum_session.py; do
  printf '$ cmp %s /opt/zhan-history/site-10/zhan-project-f8aff785/zhan-project/%s\n' "$f" "$f"
  cmp "$f" "/opt/zhan-history/site-10/zhan-project-f8aff785/zhan-project/$f"
  status=$?
  printf 'cmp exit status: %s\n' "$status"
  [ "$status" -eq 0 ] || exit "$status"
done
printf '$ cmp scripts/zhan_project.py /opt/zhan-history/site-10/zhan-project-f8aff785/zhan-project/start.py\n'
cmp scripts/zhan_project.py /opt/zhan-history/site-10/zhan-project-f8aff785/zhan-project/start.py
status=$?
printf 'cmp exit status: %s\n' "$status"
exit "$status"
