set -u
export PYTHONPATH="$PWD/backend" CONSOLE_CORE_BIN="$PWD/backend/core-rust/target/release/console-core"
export STAGE_E_MODEL_ALLOW_PAID=0 STAGE_E_MODEL_ROUTE_FILE='' CONSOLE_CORE_STREAM=0
export GENAI_SPANS_DB="$(mktemp -d)/spans.sqlite3"
python -m unittest -v stage_e.test_project_host stage_e.test_project_mount stage_e.test_project_controls stage_e.test_project_restart stage_e.test_project_events stage_e.test_batch3_core stage_e.test_e2e_workbench stage_e.test_batch2_joint stage_e.test_batch2_a_execution stage_e.test_batch2_host stage_e.test_batch1_flow stage_e.test_batch1_independent stage_e.test_member_binding members.test_batch2_c_members members.test_batch2_c_continuity members.test_batch2_c_port miniswe_adapter.test_batch2_b_send_once miniswe_adapter.test_batch2_b_budget_acceptance miniswe_adapter.test_batch2_b_mock_provider orca.test_batch2_b_budget_bridge verification.test_batch2_d_verification
joint=$?
PYTHONPATH=$PYTHONPATH:$PWD/backend/orca python -m unittest -v stage_e.continuity.test_continuity stage_e.test_cold_restart stage_e.test_d_authority_constrains_e || exit 1
python -m unittest discover -s tests/batch3_acceptance -v || exit 1
exit "$joint"
