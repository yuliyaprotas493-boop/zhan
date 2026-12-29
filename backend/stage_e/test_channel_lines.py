"""Selected copies only. No provider CLI, inbox or user directory is accessed."""
from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from . import channel_desk, personal_space


class ChannelLines(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.home = Path(self.enterContext(TemporaryDirectory()))
        self.host = personal_space.open_space(self.home,create=True)
        self.host.workbench.legacy_source = self.root
        self.at = 1_800_000_000_000
        self.enterContext(patch.object(channel_desk,"now",side_effect=lambda:self.at))

    def put(self, filename, **data):
        path = self.root/(filename+".json")
        path.write_text(json.dumps(data,ensure_ascii=False))
        return path

    def sample(self):
        status,view,kind = channel_desk.dispatch(self.host,"")
        self.assertEqual((status,kind),(200,"json"))
        self.assertIs(view["liveDispatch"],False)
        self.assertIs(view["actionAllowed"],False)
        self.assertNotIn("PRIVATE",str(view))
        self.assertNotIn(str(self.root),str(view))
        self.assertFalse(view["attention"] or view["history"])
        return view

    def stamp(self,delta=0):
        return datetime.fromtimestamp((self.at+delta)/1000,timezone.utc).isoformat()

    def test_orca_six_lines_are_historical_even_when_service_is_down(self):
        statuses = ["completed","queued","running","dispatched","failed","what"]
        path = self.put("orca-live",readAt=self.stamp(-1800001),serverRunning=False,connected=True,
                        sixLines=[dict(line=str(i),name="/PRIVATE",status=s,completedAt=self.stamp(-2000000))
                                  for i,s in enumerate(statuses)],messages=[dict(subject="PRIVATE")])
        initial = path.read_bytes()
        view = self.sample()
        self.assertTrue(view["connected"])
        group = view["lines"][0]
        self.assertIn("未检测到",group["note"])
        self.assertIn("过期",group["notice"])
        self.assertEqual([r["label"] for r in group["rows"]],
                         ["已完成","排队中","处理中","已派出","失败","状态待核对"])
        self.assertEqual([bool(r["at"]) for r in group["rows"]],[True,False,False,False,False,False])
        self.assertEqual(initial,path.read_bytes())

    def test_orca_task_fallback_matches_original_smoke_preference(self):
        self.put("orca-live",tasks=[
            dict(line="main",status="failed",task_title="sixline-main-smoke"),
            dict(line="main",status="succeeded",task_title="PRIVATE"),
            dict(line="stream",status="completed",task_title="PRIVATE",completed_at=self.stamp())])
        group = self.sample()["lines"][0]
        self.assertEqual([r["label"] for r in group["rows"]],["失败","已完成"])
        self.assertIn("推算",group["note"])
        self.assertIn("未提供采集时间",group["notice"])

    def test_static_capabilities_and_tool_answerability_are_not_authorization(self):
        record = dict(id="PRIVATE",agent="codex",kind="permission",createdAtMs=self.at-4,
                      answerable=True,summary="PRIVATE",decisionFile="/PRIVATE",expiresAtMs=self.at+1)
        self.put("sessions-live",schema="console-sessions-live/v1",generatedAt=self.stamp(-120001),
                 sessions=[dict(agent="codex",state="running",cwd="/PRIVATE",lastActivityMs=self.at-9)],
                 capabilities={"codex":{"installed":"已安装 PRIVATE"}},waitingForYou=[record,record],
                 hookEventsRecent=[dict(agent="gemini",event="BeforeAgent",atMs=self.at-15)])
        group = self.sample()["lines"][0]
        self.assertIn("过期",group["notice"])
        by_name = {r["name"]:r for r in group["rows"]}
        self.assertIn("插件安装待核对",by_name["Codex"]["detail"])
        self.assertIn("待答 1 条",by_name["Codex"]["detail"])
        self.assertEqual(by_name["Gemini"]["at"],self.at-15)
        self.assertEqual(by_name["Codex"]["label"],"处理中 1")
        self.at += 1
        self.assertNotIn("待答 1 条",str(self.sample()))

    def test_only_explicit_archived_authorization_not_hook_or_approver_name(self):
        self.put("approvals",hookInstalled=True,hookByAgent=[
            dict(agent="codex",installed=True),dict(agent="gemini",installed=False)],
            cards=[dict(agent="claude-code",id="a",kind="question",answerable=True,expiresAtMs=self.at-1)],
            history=[dict(agent="opencode-acp",id="o",kind="permission",authorized=True,
                          appliedOptionKind="reject_once",settledAtMs=self.at,decision={"approver":"PRIVATE"}),
                     dict(agent="codex",id="c",kind="permission",approver="用户",settledAtMs=self.at),
                     dict(agent="gemini",id="g",kind="permission",authorized=False,settledAtMs=self.at)])
        group = self.sample()["lines"][0]
        by_name = {r["name"]:r for r in group["rows"]}
        self.assertIn("已安装",by_name["Codex"]["label"])
        self.assertIn("未提供授权结果",by_name["Codex"]["detail"])
        self.assertIn("未安装",by_name["Gemini"]["label"])
        self.assertIn("未获授权",by_name["Gemini"]["detail"])
        self.assertIn("获授权，原记录为拒绝",by_name["OpenCode ACP"]["detail"])
        self.assertIn("已过期 1 条",by_name["Claude"]["label"])
        self.assertIn("无审批插件",group["note"])
        self.assertEqual(channel_desk.dispatch(self.host,"decide",dict(id="o",choice="approve"))[0],409)

    def test_archived_duplicate_time_future_or_failed_storage_does_not_grant(self):
        ok = dict(id="a",agent="opencode-acp",kind="permission",settledAtMs=self.at,authorized=True)
        for doc in [dict(ok,storageError="PRIVATE"),dict(ok,storageReady=False),dict(ok,settledAtMs=self.at+1),
                    dict(ok,authorized=1),dict(records=[ok,dict(ok,id="b",authorized=False)])]:
            self.put("approvals",**doc)
            self.assertNotIn("审批人获授权",str(self.sample()))

    def test_acp_handshake_and_crew_results_are_distinct(self):
        self.put("acp-live",generatedAt=self.stamp(),providers=[
            dict(provider="claude",stage="done-no-prompt",ok=True,command="PRIVATE"),
            dict(provider="mcode",stage="spawn",ok=False,err="PRIVATE"),
            dict(provider="gemini",stage="done",ok=True,streamedText="PRIVATE",permissionRequests=1)])
        earlier = dict(id="a",ts=self.stamp(-2000),member="qoder-cn",dispatchStarted=True,
                       ok=True,exit=0,reply="PRIVATE")
        later = dict(earlier,id="b",ts=self.stamp(),ok=False,dispatchStarted=False,error="PRIVATE")
        self.put("crewvela-results",records=[later,earlier])
        crew,acp = self.sample()["lines"]
        self.assertEqual(crew["rows"][0]["label"],"未发出")
        self.assertEqual([r["label"] for r in acp["rows"]],
                         ["已建会话，未发消息","启动失败","旧版记录收到回复"])
        self.put("crewvela-results",**earlier)
        self.assertIn("收到回复",self.sample()["lines"][0]["rows"][0]["label"])

    def test_broken_sources_are_isolated_and_replaced_with_no_cached_rows(self):
        self.put("approvals",records=None)
        self.put("acp-live",providers=[{"provider":"a","stage":"spawn"}])
        old = self.put("orca-live",sixLines=[{"line":"main","status":"completed"}])
        self.assertEqual(len(self.sample()["lines"]),2)
        target = old.rename(self.root/"not-selected")
        old.symlink_to(target)
        view = self.sample()
        self.assertEqual(len(view["notices"]),2)
        self.assertEqual([r["source"] for r in view["lines"]],["acp-live.json"])
        self.assertNotIn("已完成",str(view))
        self.host.workbench.legacy_source = None
        self.assertFalse(self.sample()["connected"])
        self.assertFalse(self.sample()["lines"])

    def test_envelope_and_queue_clocks_are_not_plausible_defaults(self):
        self.put("orca-live",sixLines=[dict(line="main",status="completed")],
                 readAt=self.stamp(),_envelope={"source_ok":False})
        self.put("queue",entries=[
            dict(id="one",status="failed",to="codex",attempts=2,maxAttempts=5,error="PRIVATE timeout"),
            dict(id="two",status="queued",nextAttemptAt=self.stamp(800),attempts=True),
            dict(id="three",status="delivered",roomStatus="pending",deliveredAt=self.stamp())])
        view = self.sample()
        self.assertIn("待核对",view["lines"][0]["notice"])
        first,second,third=view["queue"]
        self.assertEqual((first["attempts"],first["maxAttempts"],first["owner"]),(2,5,"Codex"))
        self.assertIn("超时",first["detail"])
        self.assertIsNone(second["attempts"])
        self.assertEqual(second["nextAttemptAt"],self.at+800)
        self.assertEqual(third["state"],"running")
        self.assertEqual(third["deliveredAt"],self.at)
