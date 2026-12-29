"""Supply unpacked old and current checkouts. Only the server subprocess changes version."""
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

from test_reminder_blackbox import ReminderBlackBox, KEY, LIST, OUTCOME, OPTION


def start(case, root):
    with patch.dict(os.environ, PYTHONPATH=str(root / "backend"), TEST_STAGE_E_STATIC=str(root)):
        return case.host.start()


def upgrade(old, new):
    from stage_e import test_deliberation_blackbox as prior
    from itertools import count
    case = ReminderBlackBox()
    case.host = prior.DeliberationBlackBox()
    case.host.setUp()
    case.serial = count()
    try:
        case.proc, case.api = start(case, old)
        source, result = case.source()
        target = case.create(KEY + "方向")
        baseline = case.change(target, "option", option=OPTION)
        assert "reminderMatches" not in baseline
        old_source = case.api(source)
        print("earlier version: two outcomes, one option on another topic")
        case.host.stop(case.proc)
        case.proc, case.api = start(case, new)
        case.assertEqual(case.api(source), dict(old_source, pins=[], reminderMatches=[]))
        case.assertEqual(case.api(target), dict(baseline, pins=[], reminderMatches=[]))
        case.enable(source, result)
        case.match(target, source, result)
        choose = case.command(target, "choose", option=OPTION)
        endpoint = target + "/events"
        selected = case.api(endpoint, choose)
        case.match(target, source, result)
        case.assertNotIn(OUTCOME, json.dumps(selected["history"], ensure_ascii=False))
        case.change(source, "pause")
        case.change(source, "forget", outcomeRevision=result["revision"])
        case.change(source, "resume")
        case.assertEqual(case.api(endpoint, choose), dict(selected, reminderMatches=[]))
        case.host.stop(case.proc)
        case.proc, case.api = start(case, new)
        case.assertEqual(case.api(endpoint, choose), dict(selected, reminderMatches=[]))
        case.assertNotIn(OUTCOME, json.dumps(case.api(LIST), ensure_ascii=False))
        case.assertEqual(case.api(source)["outcomes"], old_source["outcomes"])
        case.tearDown()
        print("new version: no retroactive pin, no reminder copied to choice history")
        print("forgotten while paused: target event replay and restart contain no withdrawn feedback")
    finally:
        if not case.host.doCleanups():
            raise AssertionError("server cleanup or side-effect checks failed")


if __name__ == "__main__":
    upgrade(*(Path(p).resolve() for p in sys.argv[1:]))
