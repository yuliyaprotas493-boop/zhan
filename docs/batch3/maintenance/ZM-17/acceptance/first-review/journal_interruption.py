"""In-process regression. Uses only disposable ZM-07 unit fixture. Does not launch, sign, review, or accept work."""
from pathlib import Path
from types import SimpleNamespace as NS
import sys
import tempfile
import os
from unittest.mock import patch
import sqlite3
scratch=Path(os.environ.get("ZHAN_AUDIT_DIR",str(Path(__file__).resolve().parent))).resolve(strict=True)
if scratch.stat().st_mode & 0o077:
    raise SystemExit("Set ZHAN_AUDIT_DIR to your own existing private directory (mode 700).")
tempfile.tempdir = str(scratch)
os.environ.update(HOME=str(scratch), TMPDIR=str(scratch), GENAI_SPANS_DB=str(scratch/"test.sqlite3"),
                  STAGE_E_MODEL_ALLOW_PAID="0", STAGE_E_MODEL_ROUTE_FILE="")
sys.path.insert(0,str(Path(sys.argv[1]).resolve(strict=True)/"backend"))
from stage_e import project_continuation as pc, continued_projects as cp
from stage_e.test_project_continuation import JournalChecks
from batch2_protocol import digest
f = JournalChecks()
try:
    f.setUp()
    assert not f.store.exists()
    def offline(*args,**kwargs):
        # The parent has just opened and closed the first journal. Simulate an
        # interruption before the SQLite handle is established.
        assert args[0].startswith(f.store.file.as_uri())
        raise sqlite3.OperationalError("test interruption opening the first journal")
    with patch.object(pc.sqlite3, "connect", offline):
        try:
            f.store.issue(f.batch, f.app)
        except sqlite3.OperationalError as e:
            print("issue", e)
    print("created", f.store.exists(), "size", f.store.file.stat().st_size if f.store.exists() else "none")
    desk = NS(profile=f.profile,owner=f.owner)
    current = NS(desktop=desk,host=NS(workbench=NS(trial=None)),personal=True)
    service = cp.Supervisor(current,None)
    for name, action in (("entries",service.journal.entries),
        ("reopen-original", lambda:service.withdraw(f.batch.plan["id"])),
        ("reopen-other",lambda:service.withdraw(digest("other")))):
        try:
            print(name,action())
        except sqlite3.OperationalError as e:
            print(name,type(e).__name__, e)
finally:
    f.doCleanups()
