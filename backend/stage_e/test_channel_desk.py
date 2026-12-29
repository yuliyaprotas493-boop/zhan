"""Owner-only projection over disposable snapshots and a real private journal."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from . import personal_space
from .project_routes import dispatch
from .routes import PREFIX

PATH = PREFIX + "/channel-desk"


def item(key, kind, **fields):
    return dict(id=key, task_id="child", type=kind, title=key+"需要核对",
                state="open", revision=1, created_at="2026-12-28T11:00:00Z", **fields)


class ChannelDeskTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home, self.src = Path(tmp.name)/"desk", Path(tmp.name)/"source"
        self.home.mkdir(mode=0o700)
        self.src.mkdir(mode=0o700)
        self.open(create=True)
        self.data = dict(schema="console-attention/v1",
                         tasks=[dict(id="parent", parent=None, instruction="核对标题", state="waiting"),
                                dict(id="child", parent="parent", channel_id="channel", owner="小春",
                                     instruction="提出修改", state="failed", error="缺少资料")],
                         channels=[dict(id="channel", name="改稿", members=["小夏", "小春"])],
                         attention=[item("答复", "reply"), item("接手", "takeover"),
                                    item("提问", "question"), item("失败", "failed"),
                                    item("申请", "approval", items=["目录", "正文"])])

    def open(self, create=False):
        self.host = personal_space.open_space(self.home, create=create)
        self.host.workbench.legacy_source = self.src

    def write(self, name="console-attention.json", data=None):
        path = self.src/name
        path.write_text(json.dumps(self.data if data is None else data, ensure_ascii=False))
        return path

    def call(self, body=None, status=200):
        got, data, kind = dispatch(self.host, PATH + ("/decide" if body is not None else ""), body)
        self.assertEqual((got, kind), (status, "json"), data)
        if got == 200:
            self.assertIs(data["liveDispatch"], False)
            self.assertIs(data["actionAllowed"], False)
        return data

    def test_disconnected_read_only_scope_and_revocation(self):
        self.host.workbench.legacy_source = None
        self.assertFalse(self.call()["connected"])
        self.call({}, 409)
        self.host.workbench.legacy_source = self.src
        self.assertFalse(self.call()["connected"])
        self.assertEqual(dispatch(self.host, PATH, {})[0], 404)
        self.assertEqual(dispatch(self.host, PATH+"/decide")[0], 404)
        self.write()
        self.host.personal_space = False
        self.call(status=403)
        self.host.personal_space = True
        uid = self.call()["attention"][0]["id"]
        with patch.object(self.host.deliberations, "authorize", side_effect=[True, True, False]):
            self.call(dict(id=uid, choice="approve"), 403)
        self.assertEqual(self.call()["history"], [])
        (self.host.root.parent/"DELIBERATIONS_REVOKED").touch()
        self.call(status=403)

    def test_old_writer_mapping_and_export_use_same_choice(self):
        from channels.channel_tasks import ChannelTasks
        ledger = self.src/"channel-tasks.json"
        store = ChannelTasks(ledger)
        channel = store.create_channel("校对", "小雨", members=["小花"])
        parent = store.post_message(channel["id"], "核对第三章")
        store.start(parent["id"])
        child = store.delegate(parent["id"], "小花", "复核段落")
        store.start(child["id"])
        store.fail(child["id"], "缺页")
        store.write_console_export(self.src/"console-attention.json")
        before = {p:p.read_bytes() for p in self.src.iterdir()}
        result = self.call()
        first, second = result["tasks"]
        self.assertEqual((first["state"], second["state"]), ("waiting", "failed"))
        self.assertEqual(second["parent"], first["id"])
        issue, = result["attention"]
        self.assertEqual(issue["task"], second["id"])
        self.assertEqual(issue["targets"], ["小雨"])
        self.call(dict(id=issue["id"], choice="reassign", note="小花"), 409)
        self.call(dict(id=issue["id"], choice="reassign", note="小雨"))
        self.assertEqual(before, {p:p.read_bytes() for p in self.src.iterdir()})
        ledger.rename(self.src/"not-selected.json")
        self.assertEqual(self.call()["attention"], [])
        self.assertEqual(self.call()["tasks"], result["tasks"])

    def test_approval_selection_question_and_restart(self):
        self.write()
        items = self.call()["attention"]
        self.assertEqual([r["kind"] for r in items], ["approval","question","failed","takeover","reply"])
        approval, question, *_, reply = (i["id"] for i in items)
        for bad in (dict(id=approval, choice="approve", items=["目录"]), dict(id=question, choice="read"),
                    dict(id=question, choice="answer", note="  "), dict(id=reply, choice="approve"),
                    dict(id=approval, choice="approve", liveDispatch=True)):
            self.call(bad, 409)
        self.call(dict(id=approval, choice="approve"))
        self.call(dict(id=question, choice="answer", note="选正式稿"))
        self.call(dict(id=reply, choice="read"))
        self.open()
        view = self.call()
        self.assertEqual([i["kind"] for i in view["attention"]], ["failed","takeover"])
        self.assertEqual(view["historyCount"], 3)
        self.assertEqual(self.call(dict(id=approval, choice="approve"))["historyCount"], 3)
        self.call(dict(id=approval, choice="reject"), 409)
        self.assertFalse(self.host.workbench.list_goals())

    def test_stale_choice_and_same_id_other_source(self):
        self.write()
        old = dict(id=self.call()["attention"][0]["id"], choice="approve")
        self.call(old)
        self.data["generated_at"] = "2026-12-29T11:20:00Z"
        self.write()
        self.assertEqual(len(self.call()["attention"]), 4)
        source = self.src
        self.src = source.parent/"other"
        self.src.mkdir(mode=0o700)
        self.write()
        self.host.workbench.legacy_source = self.src
        self.assertEqual(self.call()["history"], [])
        self.assertEqual(len(self.call()["attention"]), 5)
        self.call(old, 409)
        self.src = self.host.workbench.legacy_source = source
        self.data["attention"][-1]["items"].append("附件")
        self.write()
        self.call(old, 409)
        self.assertEqual(len(self.call()["attention"]), 5)

    def test_concurrent_conflict(self):
        self.write()
        uid = self.call()["attention"][0]["id"]
        def choose(op):
            return dispatch(self.host, PATH+"/decide", dict(id=uid, choice=op))[0]
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sorted(pool.map(choose, ["reject","approve"])), [200,409])
        self.assertEqual(self.call()["historyCount"], 1)

    def test_updated_compression_terms_must_not_inherit_prior_decision(self):
        row = dict(id="same", agent="A", sessionId="fixed", title="核对材料", status="pending",
                   contextTokens=100000, windowTokens=200000, usedPct=50.0,
                   estAfterTokens=15000, estCostUsd=.2, note="保留出处")
        def update():
            self.write("context-live.json", {"approvals":[row]})
            issue, = self.call()["attention"]
            return issue
        old = update()
        self.assertIn("0.2 美元", old["detail"])
        for key,value in (("contextTokens",180000), ("estAfterTokens",27000),
                          ("estCostUsd",.36), ("note","保留引用与出处"),
                          ("windowTokens",250000), ("usedPct",72.0)):
            row[key]=value
            current = update()
            self.assertNotEqual(current["id"], old["id"])
            self.call(dict(id=old["id"], choice="compress"),409)
            old = current
        self.assertEqual(self.call(dict(id=old["id"], choice="compress"))["attention"], [])
        row["note"]="保留全部引用与出处"
        self.assertNotEqual(update()["id"],old["id"])

    def test_queue_and_pending_compression_are_independent(self):
        self.write("queue.json", dict(running=999, entries=[
            dict(id="r", status="delivered", roomStatus="pending"), dict(id="d", status="delivered"),
            dict(id="u", status="future"), dict(id="q", status="queued"),
            dict(id="f", status="failed"), dict(id="p", status="paused"), dict(id="x",status="dead")]))
        self.write("context-live.json", dict(schema="context-live/v1", approvals=[
            dict(id="a", status="pending", title="讨论", contextTokens=5000, estAfterTokens=1250),
            dict(id="b", status="approved"), dict(id="c", status="skipped")]))
        view = self.call()
        self.assertIsNone(view["tasks"])
        self.assertEqual([r["state"] for r in view["queue"]],
                         ["running","delivered","unknown","queued","failed","paused","dead"])
        issue, = view["attention"]
        self.assertIn("预计", issue["detail"])
        self.assertEqual(self.call(dict(id=issue["id"], choice="compress"))["attention"], [])
        self.assertFalse((self.src/"context-approvals.json").exists())

    def test_no_untrusted_text_or_partial_approval(self):
        self.data["tasks"][0].update(result="旧草稿", instruction="打开 /workspace/a.txt",
                                     goalContract={"key":"隐私"}, owner="agent-1")
        self.data["attention"][-1].update(items=["目录", "Bearer 代号"],body="password=不应展示")
        self.write()
        view = self.call()
        raw = json.dumps(view, ensure_ascii=False)
        for hidden in ("旧草稿", "/workspace/", "隐私", "agent-1", "代号", "不应展示"):
            self.assertNotIn(hidden, raw)
        approval = view["attention"][0]
        self.assertNotIn("approve", approval["actions"])
        self.call(dict(id=approval["id"], choice="approve"), 409)
        self.call(dict(id=approval["id"], choice="reject", note="凭据=不该保存"), 409)

    def test_bad_ledger_link_duplicate_and_bad_queue(self):
        self.write()
        ledger = self.src/"channel-tasks.json"
        # A bad primary must not silently fall back to an older export.
        ledger.symlink_to(self.src/"console-attention.json")
        self.assertFalse(self.call()["connected"])
        self.assertTrue(self.call()["notices"])
        ledger.rename(self.src/"unselected")
        self.write("queue.json", {"entries":[dict(id="x"),dict(id="x")]})
        view = self.call()
        self.assertTrue(view["notices"])
        self.assertIsNone(view["queue"])
        self.assertEqual(len(view["tasks"]), 2)
        self.data["tasks"].append(self.data["tasks"][0])
        self.write()
        self.assertIsNone(self.call()["tasks"])

    def test_fallback_issue_only_for_failed_without_attention(self):
        self.data["attention"] = []
        self.data["tasks"].append(dict(id="other", instruction="新记录", state="future"))
        self.write()
        view = self.call()
        self.assertEqual(view["tasks"][-1]["state"], "unknown")
        issue, = view["attention"]
        self.assertEqual(issue["kind"], "failed")
        after = self.call(dict(id=issue["id"], choice="resume"))
        self.assertEqual(after["attention"], [])
        self.assertEqual(after["tasks"], view["tasks"])
