"""仅模拟飞书，不使用本机配置或网络。运行 python3 -IB scripts/test_zhan_feishu_reminder.py。"""
import contextlib
import hashlib
import io
import json
import os
import ssl
import stat
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import zhan_feishu_reminder as adapter


NOW = 1700000000
CONFIG = {"FEISHU_APP_ID": "cli_test_only", "FEISHU_APP_SECRET": "fake-secret-no-network",
          "FEISHU_CHAT_ID": "oc_fake_receiver"}
TOKEN = "fake-token-no-network"
MESSAGE_ID = "om_" + "ab12" * 8
TAG = hashlib.sha256(CONFIG["FEISHU_CHAT_ID"].encode()).hexdigest()[:12]
REMINDER = {"schema": "zhan.feishu-reminder/v1", "id": "ac" * 32, "issuedAt": NOW,
            "expiresAt": NOW + 300, "kind": "approval"}


class TestReminder(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.state = self.root / "private"
        self.state.mkdir(mode=0o700)
        self.file = self.root / "one.json"
        self.export()
        self.args = ["--reminder", str(self.file), "--state", str(self.state)]
        self.send = ["--send-once", "--expect-chat-tag", TAG]
        stack.enter_context(patch.dict(os.environ, CONFIG, clear=True))
        stack.enter_context(patch("socket.getaddrinfo", side_effect=AssertionError("禁用联网")))
        stack.enter_context(patch("socket.socket.connect", side_effect=AssertionError("禁用联网")))
        stack.enter_context(patch.object(ssl.SSLContext, "load_default_certs"))
        self.clock = stack.enter_context(patch.object(adapter.time, "time", return_value=NOW))
        self.https = stack.enter_context(patch.object(adapter.http.client, "HTTPSConnection"))
        self.conn = self.https.return_value
        self.response = self.conn.getresponse.return_value
        self.response.status = 200
        self.token = {"code": 0, "tenant_access_token": TOKEN}
        self.success = {"code": 0, "msg": "success", "data": {
            "message_id": MESSAGE_ID, "chat_id": CONFIG["FEISHU_CHAT_ID"],
            "msg_type": "text", "create_time": str(NOW * 1000),
            "sender": {"id": CONFIG["FEISHU_APP_ID"], "sender_type": "app", "id_type": "app_id"},
            "body": {"content": json.dumps({"text": "private-text"})},
        }}
        self.replies(self.token, self.success)

    def export(self, **changes):
        self.file.write_text(json.dumps({**REMINDER, **changes}), encoding="utf-8")
        self.file.chmod(0o644)

    def replies(self, *items):
        self.response.read.side_effect = [
            json.dumps(item).encode() if isinstance(item, dict) else item for item in items]

    def call(self, *args, code=2):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            result = adapter.main(self.args + list(args))
        self.assertEqual(result, code)
        self.no_leaks(output.getvalue())
        return json.loads(output.getvalue())

    def no_leaks(self, text):
        for value in [*CONFIG.values(), TOKEN, MESSAGE_ID, "private-text", str(self.root)]:
            self.assertNotIn(value, text)

    def self_check(self,*args,code=0):
        output=io.StringIO()
        with contextlib.redirect_stdout(output),contextlib.redirect_stderr(output):
            result=adapter.main(["--check-config",*map(str,args)])
        self.assertEqual(result,code)
        self.no_leaks(output.getvalue())
        self.https.assert_not_called()
        return json.loads(output.getvalue())

    def manage(self, *args, code=0):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            result = adapter.main(["--state", str(self.state), *map(str, args)])
        self.assertEqual(result, code)
        self.no_leaks(output.getvalue())
        return json.loads(output.getvalue())

    def prepare(self, minutes=60):
        result = self.manage("--prepare-binding", "--expect-chat-tag", TAG, "--valid-minutes", minutes)
        self.assertEqual(result["status"], "pending")

    def simulate_membership(self):
        self.prepare()
        self.replies(self.token, {"code":0, "data":{"is_in_chat":True}})
        self.assertEqual(self.manage("--bind", "--expect-chat-tag", TAG)["status"], "verified")
        auth, check = self.conn.request.call_args_list
        self.assertEqual(auth.args[:2], ("POST", adapter.AUTH))
        self.assertEqual(check.args[:3], ("GET", "/open-apis/im/v1/chats/" + CONFIG["FEISHU_CHAT_ID"]
                                          + "/members/is_in_chat", None))
        self.assertEqual(check.args[3]["Authorization"], "Bearer " + TOKEN)
        self.https.reset_mock()
        self.replies(self.token, self.success)

    def test_offline_binding_and_revocation_do_not_authorize_sending(self):
        self.assertEqual(self.manage("--binding-status")["status"], "unbound")
        self.assertEqual(self.call(*self.send)["status"], "unbound")
        self.assertEqual(self.manage("--bind", "--expect-chat-tag", TAG, code=2)["status"], "unbound")
        self.prepare()
        self.assertEqual(self.call(*self.send)["status"], "unbound")
        snapshot = self.state / "snapshot.json"
        with patch.object(adapter, "configuration", side_effect=AssertionError("不得读配置")):
            doc = self.manage("--binding-status", "--report", snapshot)
            self.assertEqual((doc["status"], doc["chatTag"], doc["expiresAt"]), ("pending", TAG, NOW+3600))
            self.assertEqual(json.loads(snapshot.read_bytes()), doc)
            self.assertEqual(snapshot.stat().st_mode & 0o777, 0o600)
            self.manage("--binding-status", "--report", snapshot, code=2)
            self.assertEqual(self.manage("--revoke")["status"], "revoked")
            self.assertEqual(self.manage("--revoke")["status"], "inactive")
            self.assertEqual(self.manage("--binding-status")["status"], "revoked")
        self.assertEqual(self.call(*self.send)["status"], "unbound")
        self.assertEqual(self.manage("--bind", "--expect-chat-tag", TAG, code=2)["status"], "unbound")
        self.https.assert_not_called()
        self.assertFalse(list(self.state.glob("*.log")))
        for entry in self.state.iterdir():
            self.no_leaks(entry.read_text())

    def test_no_network_for_bad_registration_or_mixed_actions(self):
        for args in [
            ("--bind",), ("--binding-status", "--expect-chat-tag", TAG), ("--revoke", "--send-once"),
            ("--prepare-binding", "--expect-chat-tag", TAG),
            ("--prepare-binding", "--expect-chat-tag", TAG, "--valid-minutes", 0),
            ("--prepare-binding", "--expect-chat-tag", TAG, "--valid-minutes", 1441),
            ("--prepare-binding", "--expect-chat-tag", "000000000000", "--valid-minutes", 1),
            ("--bind", "--expect-chat-tag", TAG, "--revoke"), ("--bind", "--reminder", self.file),
            ("--bind", "--expect-chat-tag", TAG, "--report", self.state/"blocked.json"),
            ("--bind", "--expect-chat-tag", TAG, "--send-once"),
        ]:
            self.manage(*args, code=2)
        self.assertFalse(list(self.state.iterdir()))
        self.prepare(minutes=1)
        for changes in ({"FEISHU_APP_ID":"cli_other"}, {"FEISHU_CHAT_ID":"oc_other"},
                        {"FEISHU_APP_SECRET":""}):
            with patch.dict(os.environ, changes):
                self.manage("--bind", "--expect-chat-tag", TAG, code=2)
        self.clock.return_value = NOW+60
        self.assertEqual(self.manage("--binding-status")["status"], "expired")
        self.assertEqual(self.manage("--bind", "--expect-chat-tag", TAG, code=2)["status"], "unbound")
        self.https.assert_not_called()

    def test_rejected_membership_has_no_send_right(self):
        self.prepare()
        for reply, code in [
            ({"code":0, "data":{"is_in_chat":False}}, 2),
            ({"code":0, "data":{"is_in_chat":1}}, 2),
            ({"code":0, "data":{}}, 2),
            ({"code":1, "data":{"is_in_chat":True}}, 3),
            (b'{"code":0,"data":{"is_in_chat":false,"is_in_chat":true}}', 3),
            (TimeoutError("private-text"), 3),
        ]:
            self.replies(self.token, reply)
            self.manage("--bind", "--expect-chat-tag", TAG, code=code)
            self.assertEqual(self.manage("--binding-status")["status"], "pending")
            self.assertEqual(self.call(*self.send)["status"], "unbound")
        self.assertFalse(any(call.args[1] == adapter.SEND for call in self.conn.request.call_args_list))

    def test_checked_pair_expiry_revocation_and_replacement(self):
        self.simulate_membership()
        self.assertTrue(self.call(code=0)["matched"])
        self.assertEqual(self.manage("--binding-status")["verifiedAt"], NOW)
        self.manage("--prepare-binding", "--expect-chat-tag", TAG, "--valid-minutes", 60, code=2)
        with patch.dict(os.environ, {"FEISHU_APP_ID":"cli_other"}):
            self.assertEqual(self.call(*self.send)["status"], "unbound")
        with patch.dict(os.environ, {"FEISHU_CHAT_ID":"oc_other"}):
            other = adapter.target_tag("oc_other")
            self.assertEqual(self.call("--send-once", "--expect-chat-tag", other)["status"], "unbound")
        self.clock.return_value = NOW+3600
        self.export(issuedAt=NOW+3600, expiresAt=NOW+3700)
        self.assertEqual(self.call(*self.send)["status"], "unbound")
        self.assertEqual(self.manage("--binding-status")["status"], "expired")
        self.prepare()
        self.assertEqual(self.manage("--binding-status")["status"], "pending")
        self.assertEqual(self.call(*self.send)["status"], "unbound")
        self.https.assert_not_called()

    def test_revocation_while_verifying_does_not_replace_newer_record(self):
        self.prepare()
        def during_read(*args):
            if self.response.read.call_count == 1:
                return json.dumps(self.token).encode()
            self.manage("--revoke")
            self.prepare()
            return b'{"code":0,"data":{"is_in_chat":true}}'
        self.response.read.side_effect = during_read
        self.assertEqual(self.manage("--bind", "--expect-chat-tag", TAG, code=3)["status"], "unknown")
        self.assertEqual(self.manage("--binding-status")["status"], "pending")
        self.assertEqual(self.call(*self.send)["status"], "unbound")

    def test_revoke_while_connecting_stops_next_request_and_retains_reservation(self):
        self.simulate_membership()
        def revoke():
            if self.conn.connect.call_count == 2:
                self.manage("--revoke")
        self.conn.connect.side_effect = revoke
        self.assertEqual(self.call(*self.send, code=3)["status"], "unknown")
        self.assertEqual(self.call(*self.send)["status"], "reserved")
        self.assertEqual(self.manage("--binding-status")["status"], "revoked")
        self.assertEqual(self.conn.request.call_count, 1)
        self.assertEqual(self.conn.request.call_args.args[1], adapter.AUTH)

    def test_bad_binding_file_never_authorizes(self):
        self.simulate_membership()
        journal, = self.state.iterdir()
        self.no_leaks(journal.read_text())
        journal.chmod(0o644)
        self.assertEqual(self.call(*self.send)["status"], "invalid")
        journal.chmod(0o600)
        with journal.open("ab") as f:
            f.write(b'{"op":"verify"')
        self.assertEqual(self.call(*self.send)["status"], "invalid")
        self.assertEqual(self.manage("--binding-status", code=2)["status"], "invalid")
        target = journal.rename(self.root/"saved")
        journal.symlink_to(target)
        self.assertEqual(self.call(*self.send)["status"], "invalid")
        self.https.assert_not_called()

    def test_check_configuration_does_not_need_a_reminder_or_send(self):
        with patch.object(adapter,"read_reminder",side_effect=AssertionError("未选择提醒")), \
             patch.object(adapter,"local_status",side_effect=AssertionError("不应读记录")), \
             patch.object(adapter,"send",side_effect=AssertionError("不应发送")):
            complete=self.self_check()
            self.assertEqual(complete,dict(schema="zhan.feishu-config-check/v1",checkedAt=NOW,
                connected=False,sent=False,appState="present",secretState="present",chatState="present",chatTag=TAG))
            with patch.dict(os.environ,{},clear=True):
                self.assertEqual(self.self_check(),dict(complete,appState="missing",secretState="missing",
                                                       chatState="missing",chatTag=None))
            with patch.dict(os.environ,dict(FEISHU_CHAT_ID="ou_person",FEISHU_APP_ID="invalid",
                                            FEISHU_APP_SECRET="  ")):
                self.assertEqual(self.self_check(),dict(complete,appState="invalid",secretState="missing",
                                                       chatState="invalid",chatTag=None))
        self.assertFalse(list(self.state.iterdir()))

    def test_check_configuration_incompatible_actions(self):
        with patch.object(adapter,"configuration",side_effect=AssertionError("参数错误不应取配置")):
            for options in (self.args, self.send, ["--send-once"], ["--status"], ["--expect-chat-tag",TAG],
                            ["--state",self.state], ["--reminder",self.file]):
                self.assertEqual(self.self_check(*options,code=2)["status"],"invalid")
            self.assertEqual(self.call("--report",str(self.state/"extra.json"))["status"],"invalid")
        self.assertFalse(list(self.state.iterdir()))

    def test_installed_reports_and_registration_cannot_write_into_kit(self):
        kit = self.root / "zhan-project"
        kit.mkdir(mode=0o700)
        tools = kit / "tools"
        tools.mkdir(mode=0o700)
        with patch.object(adapter, "__file__", str(tools / "zhan_feishu_reminder.py")):
            with patch.object(adapter, "configuration", side_effect=AssertionError("不能取配置")):
                for directory in (kit, tools):
                    result = self.self_check("--report", directory / "check.json", code=2)
                    self.assertIn("安装包外", result["message"])
                self.manage("--binding-status", "--report", tools / "binding.json", code=2)
                self.call("--status", "--report", str(kit / "status.json"))
                with patch.object(self, "state", tools):
                    result = self.manage("--prepare-binding", "--valid-minutes", 5,
                                         "--expect-chat-tag", TAG, code=2)
                    self.assertIn("安装包外", result["message"])
            self.prepare()
            self.self_check("--report", self.state / "check.json")
            self.assertTrue((self.state / "check.json").is_file())
            self.assertEqual(list(kit.rglob("*")), [tools])
            self.https.assert_not_called()

    def test_check_configuration_explicit_export_is_private_and_never_overwritten(self):
        path=self.state/"check.json"
        first=self.self_check("--report",path)
        before=path.read_bytes()
        self.assertEqual(json.loads(before),first)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode),0o600)
        self.assertEqual(self.self_check("--report",path,code=2)["status"],"invalid")
        self.assertEqual(path.read_bytes(),before)
        alias=self.root/"alias"
        alias.symlink_to(self.state)
        for target in (alias/"target.json",self.state/"wrong",Path("relative.json")):
            self.assertEqual(self.self_check("--report",target,code=2)["status"],"invalid")
        self.state.chmod(0o755)
        self.assertEqual(self.self_check("--report",self.state/"other.json",code=2)["status"],"invalid")
        self.assertEqual(list(self.state.iterdir()),[path])

    def test_offline_and_unbound(self):
        self.assertEqual(self.call(code=0)["chatTag"], TAG)
        self.assertEqual(self.call("--expect-chat-tag", TAG, code=0)["status"], "offline")
        for key in CONFIG:
            with patch.dict(os.environ, {key: ""}):
                self.assertEqual(self.call(code=0)["status"], "unbound")
                self.assertEqual(self.call(*self.send)["status"], "unbound")
        with patch.dict(os.environ, {"FEISHU_CHAT_ID": "ou_not_a_chat"}):
            self.assertEqual(self.call(*self.send)["status"], "unbound")
        with patch.dict(os.environ, {"FEISHU_APP_ID": "not_an_application_id"}):
            self.assertEqual(self.self_check()["appState"],"invalid")
            self.assertEqual(self.call(code=0)["status"],"unbound")
            self.assertEqual(self.call(*self.send)["status"],"unbound")
        for tail in [[], ["--expect-chat-tag", "0" * 12], ["--expect-chat-tag", TAG[:11]]]:
            self.assertEqual(self.call("--send-once", *tail)["status"], "mismatch")
        self.https.assert_not_called()
        self.assertEqual(list(self.state.iterdir()), [])

    def test_reject_invalid_files(self):
        for changes in [{"kind": "private-text"}, {"extra": "private-text"}, {"kind": []},
                        {"issuedAt": NOW + 1, "expiresAt": NOW + 301},
                        {"expiresAt": NOW + 301}, {"issuedAt": float(NOW)}, {"expiresAt": False},
                        {"schema": "old"}, {"id": "A" * 64}, {"id": "../bad"}, {"id": "b" * 63}]:
            self.export(**changes)
            self.assertEqual(self.call(*self.send)["status"], "invalid")
        raw = json.dumps(REMINDER).encode()
        for bad in [b"[]", b"{}", b"\xff", raw + b" " * 2048, b'{"kind":"approval",' + raw[1:]]:
            self.file.write_bytes(bad)
            self.assertEqual(self.call(*self.send)["status"], "invalid")
        self.export()
        self.clock.return_value = NOW + 300
        self.assertEqual(self.call(*self.send)["status"], "invalid")
        self.https.assert_not_called()
        self.assertEqual(list(self.state.iterdir()), [])

    def test_short_approval_boundaries_and_original_nonapproval_ttl(self):
        self.export(expiresAt=NOW+1)
        self.clock.return_value=NOW+0.99
        self.assertEqual(self.call(code=0)["status"],"offline")
        self.clock.return_value=NOW+1
        self.assertEqual(self.call(*self.send)["status"],"invalid")
        self.assertEqual(self.call("--status",code=0)["status"],"unknown")
        self.clock.return_value=NOW
        for end in (NOW-1,NOW,NOW+301):
            self.export(expiresAt=end)
            self.assertEqual(self.call(*self.send)["status"],"invalid")
            self.assertEqual(self.call("--status")["status"],"invalid")
        for kind in ("interruption","compression"):
            self.export(kind=kind,expiresAt=NOW+299)
            self.assertEqual(self.call(*self.send)["status"],"invalid")
            self.export(kind=kind)
            self.assertEqual(self.call(code=0)["status"],"offline")
        self.https.assert_not_called()
        self.assertFalse(list(self.state.iterdir()))

    def test_local_status_no_config_network_or_writes_even_after_expiry(self):
        self.export(expiresAt=NOW+2)
        for invalid in (self.send,["--send-once"],["--expect-chat-tag",TAG]):
            self.assertEqual(self.call("--status",*invalid)["status"],"invalid")
        self.assertFalse(list(self.state.iterdir()))
        entry = self.state/(REMINDER["id"]+".log")
        original_get = os.environ.get
        def offline(key, default=None):
            if key.startswith("FEISHU_"):
                raise AssertionError("只读查询不应读取群配置")
            return original_get(key,default)
        with patch.object(os.environ,"get",side_effect=offline):
            self.assertEqual(self.call("--status",code=0)["status"],"unknown")
            self.assertFalse(list(self.state.iterdir()))
            entry.write_text(f"reserved {NOW} {TAG} approval\n")
            entry.chmod(0o600)
            self.clock.return_value=NOW+600
            for expected,tail in (("reserved",""),("confirmed",f"confirmed {NOW+1}\n")):
                if tail:
                    with entry.open("a") as f:
                        f.write(tail)
                content,modified=entry.read_bytes(),entry.stat().st_mtime_ns
                result=self.call("--status",code=0)
                self.assertEqual(result["status"],expected)
                self.assertNotIn(TAG,str(result))
                self.assertEqual((entry.read_bytes(),entry.stat().st_mtime_ns),(content,modified))
                self.assertEqual(list(self.state.iterdir()),[entry])
            self.assertIn("不代表已读",result["message"])
        self.assertEqual(self.call(*self.send)["status"],"invalid")
        self.https.assert_not_called()

    def test_status_export_reports_only_a_private_event_tag_and_observed_state(self):
        tag = hashlib.sha256(("zhan.feishu-status/v1/" + REMINDER["id"]).encode()).hexdigest()
        for status in ("unknown", "reserved", "confirmed"):
            output = self.root / (status + ".json")
            if status != "unknown":
                entry = self.state / (REMINDER["id"]+".log")
                tail = "" if status == "reserved" else f"confirmed {NOW}\n"
                entry.write_text(f"reserved {NOW} {TAG} approval\n" + tail)
                entry.chmod(0o600)
            with patch.object(adapter, "configuration", side_effect=AssertionError("不得读取配置")):
                doc = self.call("--status", "--report", str(output), code=0)
            self.assertEqual(doc, dict(schema="zhan.feishu-status/v1", eventTag=tag, status=status, checkedAt=NOW))
            self.assertEqual(doc, json.loads(output.read_bytes()))
            self.assertEqual(output.stat().st_mode & 0o777, 0o600)
            self.call("--status", "--report", str(output), code=2)
        self.https.assert_not_called()

    def test_local_status_only_matches_complete_private_journal(self):
        entry=self.state/(REMINDER["id"]+".log")
        start=f"reserved {NOW} {TAG} approval\n"
        end=f"confirmed {NOW}\n"
        for raw in ("",end,start+end[:-1],start+end+end,start.replace("approval","compression")+end,
                    start+f"confirmed {NOW+1}\n",start+f"confirmed {NOW-1}\n",
                    start+"private-text\n"+end,"x"*257):
            entry.write_text(raw)
            entry.chmod(0o600)
            self.assertEqual(self.call("--status",code=0)["status"],"unknown")
            self.assertEqual(self.call(*self.send)["status"],"reserved")
        entry.write_text(start+end)
        entry.chmod(0o644)
        self.assertEqual(self.call("--status",code=0)["status"],"unknown")
        entry.chmod(0o600)
        temp=entry.rename(self.root/"other")
        entry.symlink_to(temp)
        self.assertEqual(self.call("--status",code=0)["status"],"unknown")
        self.assertEqual(self.call(*self.send)["status"],"reserved")
        self.https.assert_not_called()

    def test_short_approval_expires_during_connection_and_stays_reserved(self):
        self.simulate_membership()
        self.export(expiresAt=NOW+2)
        def advance():
            if self.conn.connect.call_count==2:
                self.clock.return_value=NOW+2
        self.conn.connect.side_effect=advance
        self.assertEqual(self.call(*self.send,code=3)["status"],"unknown")
        self.assertEqual(self.conn.request.call_count,1)
        self.assertEqual(self.conn.request.call_args.args[1],adapter.AUTH)
        self.assertEqual(self.call("--status",code=0)["status"],"reserved")
        self.assertEqual(self.conn.request.call_count,1)

    def test_private_files_and_directory(self):
        self.state.chmod(0o755)
        self.assertEqual(self.call(*self.send)["status"], "invalid")
        self.state.chmod(0o700)
        self.file.chmod(0o666)
        self.assertEqual(self.call(*self.send)["status"], "invalid")
        self.file.chmod(0o644)
        for index, path in [(1, self.file), (3, self.state)]:
            link = self.root / ("link" + str(index))
            link.symlink_to(path)
            self.args[index] = str(link)
            self.assertEqual(self.call(*self.send)["status"], "invalid")
            self.args[index] = str(path)
        entry = self.state / (REMINDER["id"] + ".log")
        entry.symlink_to(self.file)
        self.assertEqual(self.call(*self.send)["status"], "reserved")
        self.assertEqual(json.loads(self.file.read_text()), REMINDER)
        self.https.assert_not_called()

    def test_fixed_text_and_direct_https(self):
        self.simulate_membership()
        for i, (kind, title) in enumerate([
                ("approval", "审批"), ("compression", "话题压缩"), ("interruption", "中断回件")]):
            self.export(id=str(i) * 64, kind=kind)
            self.replies(self.token, self.success)
            self.assertEqual(self.call(*self.send, code=0)["status"], "confirmed")
            auth, send = self.conn.request.call_args_list[-2:]
            self.assertEqual(auth.args[:2], ("POST", "/open-apis/auth/v3/tenant_access_token/internal"))
            self.assertEqual(json.loads(auth.args[2]), {
                "app_id": CONFIG["FEISHU_APP_ID"], "app_secret": CONFIG["FEISHU_APP_SECRET"]})
            self.assertNotIn("Authorization", auth.args[3])
            self.assertEqual(send.args[:2], ("POST", "/open-apis/im/v1/messages?receive_id_type=chat_id"))
            self.assertEqual(send.args[3]["Authorization"], "Bearer " + TOKEN)
            payload = json.loads(send.args[2])
            self.assertEqual(set(payload), {"receive_id", "msg_type", "content", "uuid"})
            self.assertEqual(payload["receive_id"], CONFIG["FEISHU_CHAT_ID"])
            self.assertEqual(payload["msg_type"], "text")
            self.assertRegex(payload["uuid"], "^[a-f0-9]{48}$")
            self.assertEqual(json.loads(payload["content"]), {
                "text": f"《绽》有一项{title}需要你核对。请在本机的「待我定」查看，飞书回复不会触发处理。"})
        for call in self.https.call_args_list:
            self.assertEqual(call.args, ("open.feishu.cn",))
            self.assertTrue(call.kwargs["context"].check_hostname)
            self.assertEqual(call.kwargs["context"].verify_mode, ssl.CERT_REQUIRED)
        for entry in self.state.glob("*.log"):
            self.assertEqual(entry.stat().st_mode & 0o777, 0o600)
            self.assertIn("confirmed", entry.read_text())
            self.no_leaks(entry.name + entry.read_text())

    def test_strict_receipt_and_no_retry(self):
        self.simulate_membership()
        failures = [
            ({"code": 1, "msg": "private-text"},), ({"code": 0},),
            (self.token, {"code": False, "data": self.success["data"]}),
            (self.token, {"code": 1, "data": self.success["data"]}),
            (self.token, {"code": 0, "data": {}}),
            (self.token, {"code": 0, "data": {"chat_id": CONFIG["FEISHU_CHAT_ID"]}}),
            (self.token, {"code": 0, "data": {"message_id": " ", "chat_id": CONFIG["FEISHU_CHAT_ID"]}}),
            (self.token, {"code": 0, "data": {"message_id": MESSAGE_ID}}),
            (self.token, {"code": 0, "data": {"message_id": MESSAGE_ID, "chat_id": "oc_other"}}),
            (self.token, b'{"code":1,' + json.dumps(self.success).encode()[1:]),
            (self.token, TimeoutError("private-text")), (self.token, b"private-text"),
        ]
        for i, replies in enumerate(failures):
            self.export(id=f"{i:064x}")
            self.replies(*replies)
            self.assertEqual(self.call(*self.send, code=3)["status"], "unknown")
            self.assertEqual(self.call(*self.send)["status"], "reserved")
        self.assertEqual(self.conn.request.call_count, sum(map(len, failures)))
        for entry in self.state.iterdir():
            self.no_leaks(entry.read_text())
            self.assertNotIn("confirmed", entry.read_text())

    def test_redirect_and_expiry_during_handshake(self):
        self.simulate_membership()
        self.response.status = 307
        self.assertEqual(self.call(*self.send, code=3)["status"], "unknown")
        self.assertEqual(self.conn.request.call_count, 1)
        self.export(id="b" * 64)
        self.response.status = 200

        def advance():
            if self.conn.connect.call_count == 3:
                self.clock.return_value = NOW + 300
        self.conn.connect.side_effect = advance
        self.assertEqual(self.call(*self.send, code=3)["status"], "unknown")
        self.assertEqual(self.conn.request.call_count, 2)
        self.assertEqual(self.conn.request.call_args.args[1], adapter.AUTH)

    def test_crash_windows(self):
        self.simulate_membership()
        with patch.object(os, "fsync", side_effect=OSError("private-text")):
            self.assertEqual(self.call(*self.send, code=3)["status"], "unknown")
        self.assertEqual(self.call(*self.send)["status"], "reserved")
        self.https.assert_not_called()
        self.export(id="b" * 64)
        self.replies(self.token, SystemExit(99))
        with self.assertRaises(SystemExit):
            self.call(*self.send)
        self.assertEqual(self.call(*self.send)["status"], "reserved")
        self.assertEqual(self.conn.request.call_count, 2)

    def test_reservation_precedes_removed_config(self):
        self.simulate_membership()
        self.assertEqual(self.call(*self.send, code=0)["status"], "confirmed")
        with patch.dict(os.environ, {}, clear=True):
            for args in [[], self.send]:
                result = self.call(*args)
                self.assertEqual(result["status"], "reserved")
                self.assertIn("人工核对", result["message"])
        self.assertEqual(self.conn.request.call_count, 2)

    def test_directory_and_final_sync_failures(self):
        self.simulate_membership()
        fsync = os.fsync
        for failure, expected_requests in [("directory", 0), ("final", 2)]:
            self.export(id=("a" if failure == "directory" else "b") * 64)
            stages = []

            def sync(fd):
                if stat.S_ISDIR(os.fstat(fd).st_mode):
                    stage = "directory"
                else:
                    stage = "final" if self.conn.request.call_count == 2 else "initial"
                stages.append(stage)
                if stage == failure:
                    raise OSError("private-text")
                fsync(fd)

            with patch.object(os, "fsync", side_effect=sync):
                self.assertEqual(self.call(*self.send, code=3)["status"], "unknown")
            self.assertEqual(stages, ["initial", "directory"] + (["final"] if expected_requests else []))
            self.assertEqual(self.call(*self.send)["status"], "reserved")
            self.assertEqual(self.conn.request.call_count, expected_requests)

    def test_concurrent_and_reexport(self):
        self.simulate_membership()
        with contextlib.redirect_stdout(io.StringIO()), ThreadPoolExecutor(max_workers=8) as pool:
            codes = list(pool.map(adapter.main, [self.args + self.send] * 16))
        self.assertEqual(codes.count(0), 1)
        self.assertEqual(codes.count(2), 15)
        self.clock.return_value += 1000
        self.export(issuedAt=NOW + 1000, expiresAt=NOW + 1300)
        self.assertEqual(self.call(*self.send)["status"], "reserved")
        self.assertEqual(self.conn.request.call_count, 2)


if __name__ == "__main__":
    unittest.main()
