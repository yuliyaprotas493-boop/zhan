"""Selected copies only. No provider CLI, inbox or user directory is accessed."""
from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from . import channel_desk, event_stream, personal_space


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

    def test_native_crewvela_local_exports_are_separate_from_online_plan_and_acp(self):
        # Non-text fields from the two offline OpenCode CLI runs with the same question.
        local = dict(schema="zhan-crewvela-local/v1",mode="prompt",network="loopback",
                     model="Qwen3-4B-Q4_K_M",version="1.19.6",limit=1,maxOutput=64,requests=1,calls=1,
                     elapsedMs=119934,inferenceMs=112535,usage=dict(prompt=1906,completion=38,total=1944),
                     error=None,requestDigest="231143d82b6dae04b978a59fb302dbeb6193da0db63f16354423898286895267",
                     replyDigest="bce0ae973740b6bef35e71969fc58091dde4bc95cffbee2457743e8571d4fb93",
                     resultDigest="719cdb206566fc67490f9c3cdecdfa8e0018d230eece7e2d206ed69649d4f0d6")
        item = dict(id="8864652f9df4347e5a9c8434e583c7ea2c23c4cf6a5f51616e7c45a6a7f45ae1",
                    ts=self.stamp(),member="opencode-free",dispatchStarted=True,ok=True,exit=0,local=local)
        denied = dict(item,id="e1fee2bda1e1a38247ceb406ced5e239a982fffca4a93d0972682d021b0643e3",
                      ts=self.stamp(-100),ok=False,exit=1,local=dict(local,mode="denied",calls=0,limit=0,
                      elapsedMs=15950,usage=None,inferenceMs=None,error="budget_denied",replyDigest=None,
                      resultDigest="bc281a7eff13b642ca023467f0e7e7824f3bd53d869a45113ea9f0d36380ed3b"))
        def project(*records):
            self.put("crewvela-results",records=records)
            return self.sample()["lines"][0]["rows"]
        row,=project(denied)
        self.assertEqual(row["label"],"零额度，已拒绝提问")
        self.assertEqual(row["local"],denied["local"])
        old=dict(id="PRIVATE",ts=self.stamp(-20),member="opencode-free",dispatchStarted=True,ok=True,
                 exit=0,message="PRIVATE",reply="PRIVATE")
        row,legacy=project(item,old,denied)
        self.assertEqual((row["at"],row["name"],row["label"],row["local"]),
                         (self.at,"OpenCode 本机","本机记录收到回复",local))
        self.assertNotIn("免费",str(row))
        self.assertNotIn("local",legacy)
        self.assertEqual(legacy["label"],"旧版记录收到回复")
        self.assertIn("选中 2 条",row["detail"])
        for bad in (dict(item,ok=False),dict(item,id="PRIVATE"),dict(item,ts=self.stamp(1)),dict(item,exit=False),
                    dict(item,dispatchStarted=False),dict(item,member="PRIVATE"),dict(item,reply="PRIVATE"),
                    dict(old,model="zhan/Qwen3-4B-Q4_K_M"),dict(denied,exit=0),dict(denied,ok=True),
                    dict(denied,local=dict(denied["local"],usage=local["usage"]))):
            invalid,=project(bad)
            self.assertEqual(invalid["label"],"本机回执待核对")
            self.assertNotIn("local",invalid)
        for change in (dict(mode="check"),dict(model="PRIVATE"),dict(firstChunkMs=1000),dict(usage=None),
                       dict(usage=dict(local["usage"],total=1906)),dict(usage=dict(local["usage"],message="PRIVATE")),
                       dict(schema="zhan-acp-local/v1"),dict(version="PRIVATE"),dict(requests=0),
                       dict(network="PRIVATE"),dict(limit=2),dict(inferenceMs=120000),dict(resultDigest="PRIVATE")):
            invalid,=project(dict(item,local=dict(local,**change)))
            self.assertEqual(invalid["label"],"本机回执待核对")
            self.assertNotIn("local",invalid)
        ambiguous,=project(item,dict(denied,ts=item["ts"]))
        self.assertNotIn("local",ambiguous)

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

    def test_context_distinguishes_known_unavailability_without_leaking_errors(self):
        reasons = ["authentication_failed", "usage-limit", "model-unsupported",
                   "usage-limit:PRIVATE", "transcript PRIVATE"]
        self.put("context-live",schema="context-live/v1",generatedAt=self.stamp(),seats=[],approvals=[],
                 sessions=[dict(agent="codex",unknownReason="api-error:"+s,usedPct=99,
                                lastActivityAt=self.stamp(),apiError={"detail":"PRIVATE"}) for s in reasons])
        rows = self.sample()["lines"][0]["rows"]
        self.assertEqual(len(rows),5)
        for row,hint in zip(rows,("认证失败","用量上限","模型不受支持","上次请求失败","上次请求失败")):
            self.assertIn(hint,row["detail"])
            self.assertEqual(row["label"],"占比未知")
        self.assertNotIn("PRIVATE",str(rows))

    def test_context_real_percent_reverse_estimate_lower_bound_and_privacy(self):
        source = "provider真占比context_usage_ratio×实证窗口反推(估算)"
        base = dict(title="PRIVATE",sessionId="PRIVATE",seatId="PRIVATE",actionNote="PRIVATE",
                    cumulativeTokens=98989898,lastActivityAt=self.stamp(-3400))
        doc = dict(schema="context-live/v1",generatedAt=self.stamp(),sessions=[
            dict(base,agent="qoder-cn",contextTokens=40000,windowTokens=200000,usedPct=20,
                 contextSource=source,contextEstimated=True),
            dict(base,agent="qoder-cn",contextTokens=None,windowTokens=None,usedPct=17.5,
                 unknownReason="window-unknown-ratio-only",fallbackEstimate={"tokensLowerBound":600}),
            dict(base,agent="opencode",contextTokens=14000,windowTokens=200000,usedPct=7,
                 contextEstimated=True),
            dict(base,agent="codex",contextTokens=None,windowTokens=8000,usedPct=90,contextSource=source,
                 unknownReason="api-error:PRIVATE",reasonText="PRIVATE",apiError={"detail":"PRIVATE"},
                 fallbackEstimate={"tokensLowerBound":500,"method":"PRIVATE"})],
            seats=[dict(base,name="小夏",agent="qoder-cn",source=source,contextTokens=40000,
                        windowTokens=200000,usedPct=20,contextEstimated=True),
                   dict(base,name="PRIVATE",agent="qoder-cn",contextTokens=None,usedPct=None,
                        unknownReason="no-seat-session")],approvals=[])
        path = self.put("context-live",**doc)
        initial = path.read_bytes()
        with patch.object(channel_desk,"read_snapshot",wraps=channel_desk.read_snapshot) as read:
            usage = self.sample()["lines"][0]
            self.assertEqual(sum(c.args[1]=="context-live.json" for c in read.call_args_list),1)
        derived,ratio,estimated,failed = usage["rows"]
        self.assertIn("原始占比 20%",derived["label"])
        self.assertIn("反推约 40,000",derived["detail"])
        self.assertIn("窗口 200,000",derived["detail"])
        self.assertEqual(ratio["label"],"原始占比 17.5%")
        self.assertIn("窗口未知",ratio["detail"])
        self.assertIn("可见下限约 600",ratio["detail"])
        self.assertIn("估算占比 7%",estimated["label"])
        self.assertEqual(failed["label"],"占比未知")
        self.assertIn("上次请求失败",failed["detail"])
        self.assertIn("不作占比",failed["detail"])
        self.assertNotIn("98989898",str(usage))
        self.assertEqual(derived["at"],self.at-3400)
        self.assertIn("小夏",usage["seats"][0]["name"])
        self.assertIn("未找到归属",usage["seats"][1]["detail"])
        self.assertEqual(path.read_bytes(),initial)

    def test_context_normalized_missing_seats_and_invalid_numbers(self):
        self.put("context-live",generatedAt=self.stamp(-600001),sessionsTotal=9,sessionsTruncated=5,sessions=[
            dict(contextTokens=-1,windowTokens=0,usedPct=-1,fallbackLowerBound=192,
                 lastActivityAt="",unknownReason="empty-session"),
            dict(contextTokens=True,windowTokens=True,usedPct=True,unknownReason="PRIVATE"),
            dict(contextTokens=0,windowTokens=6000,usedPct=0),
            dict(contextTokens=-1,windowTokens=9000,usedPct=101,tokensLowerBound=135)])
        group = self.sample()["lines"][0]
        self.assertEqual(group["seats"],[])
        self.assertIn("未提供席位",group["note"])
        self.assertIn("部分会话",group["note"])
        self.assertIn("过期",group["notice"])
        self.assertEqual([r["label"] for r in group["rows"]],["占比未知","占比未知","占比 0%","占比未知"])
        self.assertIn("空会话",group["rows"][0]["detail"])
        self.assertIn("可见下限约 192",group["rows"][0]["detail"])
        self.assertIn("活动时间未知",group["rows"][0]["detail"])
        self.assertIn("可见下限约 135",group["rows"][3]["detail"])

    def test_estimates_are_identified_even_if_estimate_flag_was_omitted(self):
        self.put("context-live",sessions=[
            dict(contextTokens=200,windowTokens=10000,usedPct=2,contextSource="估算 PRIVATE"),
            dict(contextTokens=200,windowTokens=10000,usedPct=2,windowSource="实证反推 PRIVATE")])
        first,second = self.sample()["lines"][0]["rows"]
        self.assertEqual(first["label"],"估算占比 2%")
        self.assertIn("估算约 200",first["detail"])
        self.assertEqual(second["label"],"估算占比 2%")
        self.assertIn("窗口反推约 10,000",second["detail"])

    def test_seat_activity_is_not_current_and_approvals_fail_independently(self):
        self.put("context-live",schema="context-live/v1",seats=[
            dict(name="小夏",agent="api-shell",lastActivityAt=self.stamp(-9000),
                 contextTokens=100,windowTokens=None,usedPct=None,source="PRIVATE"),
            dict(name="小春",agent="muse",unknownReason="host-not-exposed")],approvals="PRIVATE")
        view = self.sample()
        group = view["lines"][0]
        self.assertIn("未提供会话明细",group["note"])
        self.assertIn("上次派活记录",group["seats"][0]["detail"])
        self.assertIn("宿主没有提供",group["seats"][1]["detail"])
        self.assertIn("压缩申请",str(view["notices"]))
        self.put("context-live",schema="context-live/v1",sessions=None,approvals=[
            dict(id="compress",status="pending",title="正文",contextTokens=5032)])
        status,view,_ = channel_desk.dispatch(self.host,"")
        self.assertEqual(status,200)
        self.assertIn("旧版上下文用量",str(view["notices"]))
        self.assertEqual(view["attention"][0]["kind"],"compression")
        self.assertFalse(view["lines"])

    def test_public_opencode_receipts_and_legacy_probe_are_distinct(self):
        # Public numeric fields from the isolated 1.19.6 trial. No model or tool is invoked.
        local = dict(schema="zhan-acp-local/v1",mode="prompt",model="Qwen3-4B-Q4_K_M",
                     network="loopback",requests=1,calls=1,limit=1,maxOutput=64,
                     firstChunkMs=114443,elapsedMs=114911,inferenceMs=103504,
                     usage=dict(prompt=1906,completion=38,total=1944),error=None,
                     requestDigest="231143d82b6dae04b978a59fb302dbeb6193da0db63f16354423898286895267",
                     replyDigest="00b9cc975097213c443d4133cc5d6d9f91844726cf1b93b14ffbbfad8ab790b2")
        probe = dict(provider="opencode",stage="done",ok=True,stopReason="end_turn",protocolVersion=1,
                     agent=dict(name="OpenCode",version="1.19.6"),permissionRequests=0,local=local,
                     streamedText="PRIVATE",sessionId="PRIVATE")
        old = dict(provider="gemini",stage="done",ok=True,streamedText="PRIVATE")
        def project(item):
            self.put("acp-live",generatedAt=self.stamp(),providers=[item,old])
            first,second=self.sample()["lines"][0]["rows"]
            self.assertEqual(second["label"],"旧版记录收到回复")
            self.assertNotIn("local",second)
            return first
        row=project(probe)
        self.assertEqual(row["label"],"本机记录收到回复")
        self.assertEqual(row["local"],local)
        denied=dict(local,mode="denied",calls=0,limit=0,error="budget_denied",firstChunkMs=None,
                    inferenceMs=None,usage=None,replyDigest=None)
        refused=dict(probe,stage="session/prompt",ok=False,stopReason=None,local=denied)
        self.assertEqual(project(refused)["label"],"零额度，已拒绝提问")
        check=dict(denied,mode="check",requests=0,requestDigest=None,error=None)
        self.assertEqual(project(dict(probe,stage="done-no-prompt",stopReason=None,local=check))["label"],
                         "本机已建会话，未提问")
        failed=project(dict(refused,local=dict(denied,error="PRIVATE")))
        self.assertEqual(failed["label"],"本机发送消息失败")
        self.assertNotIn("local",failed)
        for fields in [dict(usage=dict(prompt=1,completion=1,total=4)),dict(usage=None),
                       dict(usage=dict(local["usage"],secret="PRIVATE")),dict(firstChunkMs=114912),
                       dict(inferenceMs=True),dict(usage=dict(prompt=4090,completion=1,total=4091)),
                       dict(network="PRIVATE"),dict(question="PRIVATE"),dict(error="PRIVATE"),
                       dict(requestDigest="PRIVATE"),dict(replyDigest=None),dict(calls=0),dict(requests=True),
                       dict(maxOutput=65),dict(model="PRIVATE"),dict(mode="check"),dict(schema="PRIVATE")]:
            row=project(dict(probe,local=dict(local,**fields)))
            self.assertEqual(row["label"],"本机回执待核对")
            self.assertNotIn("local",row)
        for item in (dict(probe,stopReason="max_tokens"),dict(probe,local=None),
                     dict(probe,permissionRequests=1),dict(probe,protocolVersion=True),
                     dict(probe,agent={"name":"PRIVATE"}),dict(refused,local=dict(denied,calls=1))):
            self.assertEqual(project(item)["label"],"本机回执待核对")

    def test_pending_count_reads_only_attention_and_excludes_replies_and_decisions(self):
        self.put("console-attention",schema="console-attention/v1",channels=[],
                 tasks=[dict(id="f",state="blocked",instruction="需要核对")],
                 attention=[dict(id="r",type="reply",state="open",title="答复"),
                            dict(id="a",type="approval",state="open",title="批准",items=["正文"])])
        self.put("context-live",approvals=[dict(id="cc",status="pending",title="压缩",contextTokens=2300)])
        self.put("queue",entries=None)
        self.put("orca-live",sixLines=None)
        book = self.host.deliberations

        def count():
            with book._db() as db:
                return channel_desk.count_pending(db,self.root,book)

        with patch.object(channel_desk,"_queue",side_effect=AssertionError), \
             patch("stage_e.channel_lines.project",side_effect=AssertionError):
            self.assertEqual(count(),(3,False))
        code,view,_ = channel_desk.dispatch(self.host,"")
        self.assertEqual(code,200)
        self.assertEqual(len(view["attention"]),4)
        uid = next(i["id"] for i in view["attention"] if i["kind"]=="approval")
        self.assertEqual(channel_desk.dispatch(self.host,"decide",dict(id=uid,choice="reject"))[0],200)
        self.assertEqual(count(),(2,False))
        self.put("context-live",approvals=None)
        self.assertEqual(count(),(1,True))

    def test_pending_count_discards_results_on_scope_change(self):
        self.put("context-live",approvals=[dict(id="cc",status="pending",title="压缩",contextTokens=2300)])
        book = self.host.deliberations
        with book._db() as db:
            self.assertEqual(channel_desk.count_pending(db,None,book),(0,False))
            self.assertEqual(channel_desk.count_pending(db,self.root/"missing",book),(0,True))
            self.assertEqual(channel_desk.count_pending(db,self.root,book),(1,False))
            with patch.object(channel_desk,"_scope",side_effect=["a","b"]):
                self.assertEqual(channel_desk.count_pending(db,self.root,book),(0,True))

    def test_only_one_hint_after_authorized_commit(self):
        self.put("context-live",approvals=[dict(id="cc",status="pending",title="压缩",contextTokens=2300)])
        book = self.host.deliberations
        hub = self.host.workbench.dialogue_hub = event_stream.Hub()
        hint = hub.dialogue_changed
        def notify():
            with book._db() as db:
                self.assertEqual(channel_desk.count_pending(db,self.root,book),(0,False))
            hint()
        with patch.object(hub,"dialogue_changed",side_effect=notify) as changed:
            view = channel_desk.dispatch(self.host,"")[1]
            body = dict(id=view["attention"][0]["id"],choice="skip")
            with patch.object(book,"authorize",side_effect=[True,True,False]):
                self.assertEqual(channel_desk.dispatch(self.host,"decide",body)[0],403)
            changed.assert_not_called()
            for _ in range(2):
                self.assertEqual(channel_desk.dispatch(self.host,"decide",body)[0],200)
            self.assertEqual(channel_desk.dispatch(self.host,"decide",dict(body,choice="compress"))[0],409)
            changed.assert_called_once_with()
            self.assertEqual(hub.resume(None)[0],1)
