"""Run existing acceptance and budget tests in a dedicated child process."""
import sys
from unittest.mock import patch

from performance import artifact_walk, host_walk
from performance.indent_store import StateJson
from performance.session_ledger import VersionLedger
from performance.test_batch2_e_io_wired import replay


def main(library):
    fmt = StateJson(library)
    with patch("stage_g.scan.tree_hashes", artifact_walk.hashes), \
            patch("miniswe_adapter.host_acceptance.candidate_revision", host_walk.revision), \
            patch("miniswe_adapter.host_acceptance._files", host_walk.inventory), \
            patch("genorg.org_base.json", fmt):
        passed = replay(VersionLedger)
    print("native saves", fmt.encoded, "fallbacks", fmt.fallbacks, file=sys.stderr)
    return not (passed and fmt.encoded)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
