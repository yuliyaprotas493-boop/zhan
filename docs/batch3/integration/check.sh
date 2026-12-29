#!/usr/bin/env bash
# From repo root, with release binaries built. Preserve each suite's result.
set -u
export PYTHONPATH="$PWD/backend" CONSOLE_CORE_BIN="$PWD/backend/core-rust/target/release/console-core"
export STAGE_E_MODEL_ALLOW_PAID=0 STAGE_E_MODEL_ROUTE_FILE='' CONSOLE_CORE_STREAM=0
tmp=$(mktemp -d)
export GENAI_SPANS_DB="$tmp/spans.db"
failed=0
suite() {
  echo "+ $*"
  python3 -m unittest "$@" || failed=1
}
suite stage_e.test_batch3_core stage_e.test_project_host stage_e.test_e2e_workbench stage_e.test_batch2_joint stage_e.test_batch2_a_execution stage_e.test_batch2_host stage_e.test_batch1_flow stage_e.test_batch1_independent stage_e.test_member_binding members.test_batch2_c_members members.test_batch2_c_continuity members.test_batch2_c_port miniswe_adapter.test_batch2_b_send_once miniswe_adapter.test_batch2_b_budget_acceptance miniswe_adapter.test_batch2_b_mock_provider orca.test_batch2_b_budget_bridge verification.test_batch2_d_verification
suite stage_e.test_project_mount genorg.test_organization docs.batch3.test_station_proposal
suite discover -s tests/batch3_acceptance -v
suite discover -s backend/performance -t backend
PYTHONPATH="$PYTHONPATH:$PWD/backend/orca" suite orca.test_spend_history orca.test_spend_upgrade miniswe_adapter.test_budget_crash_restart
exit "$failed"
