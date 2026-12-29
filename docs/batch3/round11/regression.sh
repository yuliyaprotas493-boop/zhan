set -eu
python -m unittest -v members.test_office members.test_continuity_archive stage_e.test_member_activity stage_e.test_office_blackbox members.test_constitution stage_e.test_constitution stage_e.test_fixed_roster stage_e.test_roster_lifecycle members.test_batch2_c_members members.test_batch2_c_continuity members.test_batch2_c_port stage_e.test_round8 stage_e.test_duplicate_review stage_e.test_local_options stage_e.test_auto_flow stage_e.test_local_capacity stage_e.test_intent_preview stage_e.test_local_project stage_e.test_project_mount stage_e.test_r6_independent stage_e.test_local_review stage_e.test_project_controls stage_e.test_project_restart stage_e.test_project_events stage_e.test_acceptance_learning
python -u docs/batch3/round11/browser.py "${1:?output directory required}"
CHROMIUM_PATH=/usr/bin/chromium python docs/batch3/round7/preview.py
CHROMIUM_PATH=/usr/bin/chromium python scripts/test-batch1-v9.py
