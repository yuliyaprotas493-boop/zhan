#!/bin/bash
set -eu
umask 077
here=$(cd "$(dirname "$0")" && pwd)
export TMPDIR=$(mktemp -d "$here/../private/isolated.XXXXXXXX")
export PYTHONPATH="$PWD/backend" PYTHONDONTWRITEBYTECODE=1 STAGE_E_MODEL_ALLOW_PAID=0 STAGE_E_MODEL_ROUTE_FILE="" GIT_OPTIONAL_LOCKS=0
nice -n 12 python -B -m unittest -v \
 stage_e.test_addendum_qa.AddendumQA.test_valid_unknown_sealed_once_never_creates_a_decision \
 stage_e.test_unresolved_review.InterruptedReview.test_consent_and_unknown_are_separate_from_waiting \
 stage_e.test_review_meter_qa.ReviewMeterQA.test_once_only_restart_and_no_route_to_work \
 stage_e.test_inconclusive_review.Inconclusive.test_held_review_never_authorizes_work_and_joint_binds_prior
