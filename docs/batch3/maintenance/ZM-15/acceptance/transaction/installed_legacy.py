"""Load release modules first, adding only test modules from the checkout."""
import os, sys
from pathlib import Path
root=Path(os.environ['ZHAN_QA_PACKAGE']).resolve()
sys.path.insert(0,str(root/'backend'))
import stage_e
stage_e.__path__.append('/opt/zhan-history/site-11/backend/stage_e')
import intake
for module in [intake.pc,intake.shelf,intake.ws,intake.personal_intake,intake.ledger]:
    assert Path(module.__file__).is_relative_to(root),module
import unittest
from intake import Contract
from expanded import Expanded
from edges import Edges
from oldpaths import Older
unittest.main(verbosity=2)
