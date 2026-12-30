"""Disposable owner spaces and synthetic local journals only. Never bind or send."""
from concurrent.futures import ThreadPoolExecutor
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from batch2_protocol import Refusal
from . import dialogue, feishu_desk as desk, personal_space
from .dialogue_store import Conflict

APP, CHAT = "cli_demo_only", "oc_synthetic_demo"
APP_TAG, TAG = (sha256(s.encode()).hexdigest()[:12] for s in (APP, CHAT))
READ = dict(op="feishu")
ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / ("tools" if (ROOT / "start.py").is_file() else "scripts") / "zhan_feishu_reminder.py"


def prepare(view, **changes):
    body = dict(op="feishu", action="prepare", expected=view["revision"], chatTag=TAG, minutes=60)
    return dict(body, **changes)


def revoke(view):
    return dict(op="feishu", action="revoke", expected=view["revision"])


class FeishuDesk(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.state = self.root / "state"
        self.file = self.state / "feishu-binding-v1.jsonl"
        self.state.mkdir(mode=0o700)
        space = self.root / "space"
        space.mkdir(mode=0o700)
        self.host = personal_space.open_space(space, create=True)
        self.wb = self.host.workbench
        self.service = dialogue.Dialogue(self.host)
        self.addCleanup(self.service.close)

    def attach(self, app=APP, chat=CHAT):
        config = desk.configure(self.state, app, chat)
        self.addCleanup(config.close)
        self.wb.feishu_config = config
        return config

    def handle(self, body=READ):
        view = desk.handle(self.service, body)
        self.assertEqual(set(view), {"version","liveDispatch","actionAllowed","connected","revision","record","target"})
        self.assertIs(view["liveDispatch"], False)
        self.assertIs(view["actionAllowed"], False)
        self.assertEqual(view["version"], 1)
        self.assertRegex(view["revision"], "^[0-9a-f]{64}$")
        for forbidden in (str(self.state), APP, CHAT, "generation", "synthetic-secret"):
            self.assertNotIn(forbidden, str(view))
        return view

    def cli(self, *args):
        # Only offline management commands are used. No inherited credentials.
        result = subprocess.run([sys.executable, "-IB", CLI, "--state", self.state, *args], timeout=5,
                                capture_output=True, check=True,
                                env=dict(FEISHU_APP_ID=APP, FEISHU_CHAT_ID=CHAT, FEISHU_APP_SECRET="synthetic-secret"))
        return json.loads(result.stdout)

    def test_disconnected_and_missing_ids(self):
        self.assertIsNone(desk.configure(None, "", None))
        initial = self.handle()
        self.assertIs(initial["connected"], False)
        self.assertIsNone(initial["record"])
        self.assertIsNone(initial["target"])
        with self.assertRaises(Conflict):
            self.handle(prepare(initial))
        self.attach(None, "")
        view = self.handle()
        self.assertIs(view["connected"], True)
        self.assertIsNone(view["target"])
        self.assertEqual(view["record"]["status"], "unbound")
        with self.assertRaises(Conflict):
            self.handle(prepare(view))
        self.assertEqual(list(self.state.iterdir()), [])

    def test_private_explicit_existing_directory_and_valid_pair_only(self):
        for app, chat in ((APP, None), ("", CHAT), (APP, "oc_"), ("cli_\n", CHAT),
                          (False, ""), (APP, []), (APP, "oc_" + "a"*129)):
            with self.assertRaises(ValueError):
                desk.configure(self.state, app, chat)
        link = self.root / "link"
        link.symlink_to(self.root, target_is_directory=True)
        fifo = self.root / "pipe"
        os.mkfifo(fifo)
        self.state.chmod(0o750)
        for path in (None, self.state, "relative", self.root / "missing", fifo, link / "space"):
            with self.assertRaises(ValueError) as error:
                desk.configure(path, APP, CHAT)
            for value in (str(self.root), APP, CHAT):
                self.assertNotIn(value, str(error.exception))
        self.assertFalse((self.root / "missing").exists())

    def test_no_network_and_cli_interoperability(self):
        with patch("socket.socket.connect", side_effect=AssertionError("network")):
            config = self.attach()
            view = self.handle()
            self.assertEqual(view["target"], dict(appTag=APP_TAG, chatTag=TAG))
            self.assertEqual(view["revision"], self.handle()["revision"])
            self.assertNotIn(APP, str(vars(config)))
            self.assertNotIn(CHAT, str(vars(config)))
            pending = self.handle(prepare(view, minutes=1440))
            self.assertEqual(pending["record"]["status"], "pending")
            self.assertEqual(pending["record"]["expiresAt"] - pending["record"]["preparedAt"], 86400)
            self.assertEqual(pending["record"]["chatTag"], TAG)
            self.assertEqual(pending["record"]["appTag"], APP_TAG)
            cli = self.cli("--binding-status")
            self.assertEqual(pending["record"], dict(cli, checkedAt=pending["record"]["checkedAt"]))
            self.assertEqual(self.cli("--revoke")["status"], "revoked")
            self.assertEqual(self.cli("--prepare-binding", "--expect-chat-tag", TAG, "--valid-minutes", "1")["status"], "pending")
            with self.assertRaises(Conflict):
                self.handle(revoke(pending))
            self.assertNotEqual(self.handle()["revision"], pending["revision"])
            self.attach(None, None)
            current = self.handle()
            self.assertIsNone(current["target"])
            self.assertEqual(self.handle(revoke(current))["record"]["status"], "revoked")
            self.assertEqual(self.cli("--binding-status")["status"], "revoked")
            for forbidden in (APP, CHAT, "synthetic-secret"):
                self.assertNotIn(forbidden, self.file.read_text())

    def test_revocation_prevents_old_cli_confirmation(self):
        self.attach()
        pending = self.handle(prepare(self.handle()))
        fd = os.open(self.state, os.O_DIRECTORY | os.O_RDONLY)
        try:
            cli = desk._Binding(self.state, fd)
            old = cli.match(APP, CHAT, "pending")
            self.assertIsNotNone(old)
            revoked = self.handle(revoke(pending))
            self.handle(prepare(revoked))
            with self.assertRaises(ValueError):
                cli.confirm(old)
            self.assertEqual(cli.snapshot()["status"], "pending")
        finally:
            os.close(fd)

    def test_exact_contract_and_independent_tag(self):
        self.attach()
        view = self.handle()
        bad = [None, [], {}, dict(READ, action=None), dict(READ, minutes=60), revoke(view),
               dict(revoke(view), minutes=60), dict(READ, path=str(self.root)),
               prepare(view, action="bind"), prepare(view, action="send"), prepare(view, op="other"),
               prepare(view, expected=0), prepare(view, expected="f"*64), prepare(view, secret="synthetic-secret")]
        bad.extend(prepare(view, minutes=m) for m in (0, True, 1441, 1.0, "1"))
        bad.extend(prepare(view, chatTag=t) for t in ("", 0, "f"*12, TAG.upper(), APP_TAG, TAG+"\n"))
        for body in bad:
            with self.assertRaises(Conflict):
                self.handle(body)
        self.assertFalse(self.file.exists())

    def test_single_winner_and_replay(self):
        self.attach()
        view = self.handle()
        def submit(_):
            try:
                return self.handle(prepare(view))
            except Conflict:
                return None
        with ThreadPoolExecutor(max_workers=3) as pool:
            winners = list(filter(None, pool.map(submit, range(3))))
        self.assertEqual(len(winners), 1)
        pending = winners[0]
        with self.assertRaises(Conflict):
            self.handle(prepare(pending))
        revoked = self.handle(revoke(pending))
        for stale in (prepare(view), revoke(pending), revoke(revoked)):
            with self.assertRaises(Conflict):
                self.handle(stale)
        self.assertEqual(len(self.file.read_text().splitlines()), 2)
        self.assertEqual(self.handle(prepare(revoked))["record"]["status"], "pending")

    def test_session_change_reconnect_ticket_timeout_and_expiry(self):
        self.attach()
        first = self.handle()
        self.wb.session = "new-session"
        with self.assertRaises(Conflict):
            self.handle(prepare(first))
        current = self.handle()
        self.attach()
        with self.assertRaises(Conflict):
            self.handle(prepare(current))
        current = self.handle()
        state, issued, key = self.service._feishu_ticket
        self.service._feishu_ticket = state, issued - 300, key
        with self.assertRaises(Conflict):
            self.handle(prepare(current))
        pending = self.handle(prepare(self.handle(), minutes=1))
        with patch.object(desk.time, "time", return_value=pending["record"]["expiresAt"]):
            with self.assertRaises(Conflict):
                self.handle(revoke(pending))
            expired = self.handle()
            self.assertEqual(expired["record"]["status"], "expired")
            with self.assertRaises(Conflict):
                self.handle(revoke(expired))
            self.assertEqual(self.handle(prepare(expired))["record"]["status"], "pending")

    def test_recheck_grant_before_write(self):
        self.attach()
        view = self.handle()
        with patch.object(self.host.deliberations, "authorize", side_effect=[True, False]):
            with self.assertRaises(Refusal):
                self.handle(prepare(view))
        self.assertFalse(self.file.exists())
        with self.assertRaises(Conflict):
            self.handle(prepare(view))
        self.host.personal_space = False
        with self.assertRaises(Refusal):
            self.handle()

    def test_busy_or_closed_never_writes(self):
        config = self.attach()
        view = self.handle()
        fd = os.open(self.state, os.O_DIRECTORY | os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            with self.assertRaisesRegex(Conflict, "正忙"):
                self.handle()
            with self.assertRaisesRegex(Conflict, "正忙"):
                self.handle(prepare(view))
        finally:
            os.close(fd)
        config.close()
        with self.assertRaises(Conflict):
            self.handle(prepare(view))
        self.assertFalse(self.file.exists())

    def test_directory_inode_permissions_and_swaps(self):
        self.attach()
        view = self.handle()
        self.state.chmod(0o755)
        with self.assertRaises(Conflict):
            self.handle()
        self.state.chmod(0o700)
        old = self.state.rename(self.root / "old")
        self.state.mkdir(mode=0o700)
        with self.assertRaises(Conflict):
            self.handle(prepare(view))
        self.assertEqual(list(old.iterdir()), [])
        self.assertEqual(list(self.state.iterdir()), [])

    def test_swap_while_rechecking_owner_cannot_redirect_write(self):
        self.attach()
        view = self.handle()
        old = self.root / "previous"
        checks = 0
        def authorize():
            nonlocal checks
            checks += 1
            if checks == 2:
                self.state.rename(old)
                self.state.mkdir(mode=0o700)
            return True
        with patch.object(self.host.deliberations, "authorize", side_effect=authorize):
            with self.assertRaises(Conflict):
                self.handle(prepare(view))
        self.assertEqual(list(old.iterdir()), [])
        self.assertEqual(list(self.state.iterdir()), [])

    def test_fifo_links_and_malformed_records(self):
        self.attach()
        os.mkfifo(self.file)
        with self.assertRaises(Conflict):
            self.handle()
        self.file.rename(self.root / "old-pipe")
        self.file.symlink_to(self.root / "old-pipe")
        with self.assertRaises(Conflict):
            self.handle()
        self.file.rename(self.root / "old-link")
        self.file.write_bytes(b'{"op":"prepare","at":1}\n')
        self.file.chmod(0o600)
        with self.assertRaises(Conflict):
            self.handle()
        with self.assertRaises(ValueError):
            desk.configure(self.state)

    def test_reject_rewritten_prefix_with_identical_last_entry(self):
        self.attach()
        first = self.handle(prepare(self.handle()))
        self.handle(prepare(self.handle(revoke(first))))
        history = self.file.read_bytes()
        generation = json.loads(history.splitlines()[0])["generation"].encode()
        replacement = b"0"*32 if generation != b"0"*32 else b"1"*32
        self.file.write_bytes(history.replace(generation, replacement, 1))
        with self.assertRaises(Conflict):
            self.handle()

    def test_replaced_deleted_and_rewound_history(self):
        self.attach()
        pending = self.handle(prepare(self.handle()))
        first = self.file.read_bytes()
        self.handle(revoke(pending))
        original = self.file.rename(self.root / "old-log")
        with self.assertRaises(Conflict):
            self.handle()
        self.file.write_bytes(original.read_bytes())
        self.file.chmod(0o600)
        with self.assertRaises(Conflict):
            self.handle()
        self.file.rename(self.root / "copy")
        original.rename(self.file)
        self.file.write_bytes(first)
        with self.assertRaises(Conflict):
            self.handle()
