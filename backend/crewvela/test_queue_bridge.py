import json, os, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
# prevent adapter import creating project data in test runs
_tmp=tempfile.TemporaryDirectory()
os.environ.setdefault('CREWVELA_DATA_DIR',_tmp.name)
import queue_bridge as q

def configure(root):
    import datetime
    source = dict(id="free", adapter="gemini", platform="Gemini CLI", quotaPool="pool",
                  quotaProvider="minimax", funding="free", models=[
                      dict(id=m, effortOrder=["low"], capabilities=["text"]) for m in ("empty", "backup")])
    (root/"model-sources.json").write_text(json.dumps(dict(version=1, sources=[source])))
    lanes = [dict(model=m, remain_week_pct=v, remain_5h_pct=v) for m,v in (("empty",0),("backup",80))]
    (root/"quota-live.json").write_text(json.dumps(dict(
        fetched_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
        providers=[dict(provider="minimax", ok=True, lanes=lanes)])))


class QueueBridge(unittest.TestCase):
    def test_failure_retry_success_no_duplicate_and_paid_gate(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'messages.jsonl'; db=Path(d)/'outbox.db'; live=Path(d)/'live.json'
            configure(Path(d))
            data = patch.object(q, 'DATA', d)
            data.start()
            self.addCleanup(data.stop)
            def records(): return [json.loads(x) for x in p.read_text().splitlines()]
            p.write_text('\n'.join(json.dumps(m) for m in [dict(id='one',to='gemini',text='hello',delivered=False),dict(id='paid',to='codex',text='hi',delivered=False)])+'\n')
            with patch.object(q,'LOG',str(Path(d)/'log')), patch.object(sys,'argv',['queue_bridge.py','--queue',str(p)]), patch.dict(os.environ,{'OUTBOX_DB':str(db),'OUTBOX_LIVE':str(live)}), patch.object(q.sendq,'DB_PATH',db), patch.object(q.sendq,'LIVE_PATH',live), patch.object(q.sendq,'BACKOFF_BASE',0.01), patch.object(q.adapter,'ask',return_value={'ok':False,'error':'offline','dispatchStarted':False}) as ask:
                self.assertEqual(q.main(),0); self.assertEqual(ask.call_count,1); self.assertEqual(ask.call_args.kwargs['free_model'],'backup'); self.assertFalse(records()[0]['delivered']); self.assertEqual(len(records()),2)
                self.assertEqual(json.loads(live.read_text())['counts']['failed'],1)
                import time; time.sleep(.03)
                ask.return_value={'ok':True,'reply':'done','id':'r','duration_s':.1}
                self.assertEqual(q.main(),0); self.assertTrue(records()[0]['delivered']); self.assertFalse(records()[1]['delivered']); self.assertEqual(len(records()),3)
                q.main(); self.assertEqual(ask.call_count,2); self.assertEqual(len(records()),3)



class DispatchChecks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        configure(self.root)
        self.enterContext(patch.object(q, 'DATA', temp.name))
        self.enterContext(patch.dict(os.environ, {'GEMINI_MODEL':'empty'}, clear=True))

    def test_no_replay_after_uncertain_send(self):
        with patch.object(q.adapter, 'ask', side_effect=BlockingIOError) as ask:
            with self.assertRaises(BlockingIOError):
                q.dispatch_member('gemini','text',{})
            ask.assert_called_once()

    def test_revoke_before_send(self):
        choices = q.routes.candidates(self.root, 'gemini')
        self.assertTrue(choices)
        with patch.object(q.routes, 'candidates', side_effect=[choices, []]), patch.object(q.adapter, 'ask') as ask:
            with self.assertRaises(q.sendq.SendFailed):
                q.dispatch_member('gemini','text',{})
            ask.assert_not_called()

    def test_no_paid_or_unknown_quota(self):
        path = self.root/'model-sources.json'
        config = json.loads(path.read_text())
        for funding in ('subscription','metered'):
            config['sources'][0]['funding'] = funding
            path.write_text(json.dumps(config))
            self.assertEqual(q.free_routes(),set())
        configure(self.root)
        (self.root/'quota-live.json').unlink()
        self.assertEqual(q.free_routes(),set())

    def test_queue_waits_without_restart_and_recovers(self):
        import watchdog
        path = self.root/"messages.jsonl"
        path.write_text(json.dumps(dict(id="one",to="gemini",text="hello",delivered=False)))
        with patch.object(watchdog,"QUEUE",path), patch.object(watchdog,"outbox_by_queue_id",return_value=({},{})):
            (self.root/"quota-live.json").unlink()
            blocked = []
            self.assertEqual(watchdog.queue_backlog(blocked),(0,None))
            self.assertEqual(blocked,["gemini"])
            configure(self.root)
            self.assertEqual(watchdog.queue_backlog()[0],1)

    def test_actual_arguments_and_partial_failure(self):
        # Mock the provider only. The quota checks still run the real Rust
        # decision process through the standard library's subprocess.run.
        with patch.object(q.adapter,"_persist",side_effect=lambda rec:rec), patch.object(q.adapter,"subprocess") as cli:
            run = cli.run
            with patch.object(q.adapter, "MEMBERS", {**q.adapter.MEMBERS,
                    "gemini": (*q.adapter.MEMBERS["gemini"][:3], None, 30)}):
                self.assertFalse(q.dispatch_member("gemini","text",{})["dispatchStarted"])
                run.assert_not_called()
                os.environ["GEMINI_API_KEY"]="fixture"
                run.return_value=subprocess.CompletedProcess([],0,'{"response":"reply"}','')
                self.assertTrue(q.dispatch_member("gemini","text",{})["ok"])
                self.assertEqual(run.call_args.args[0][4],"backup")
            events = '{"type":"text","part":{"text":"partial"}}\n{"type":"error"}'
            self.assertTrue(q.adapter.extract("opencode-free",events).startswith("[error]"))

    def test_codex_gateway(self):
        url = 'https://gateway.invalid/v1'
        os.environ.update(CODEX_HOME=str(self.root), CODEX_MODEL='test', CONSOLE_CODEX_GATEWAY=url)
        (self.root/'config.toml').write_text('model_provider="private"\n[model_providers.private]\nbase_url="'+url+'"\nenv_key="TEST_KEY"')
        with patch.object(q.adapter,'_persist',side_effect=lambda rec:rec), patch.object(q.adapter.subprocess,'run') as run:
            self.assertFalse(q.adapter.ask('codex','text')['dispatchStarted'])
            os.environ.update(TEST_KEY='fixture', OPENAI_BASE_URL='https://wrong.invalid')
            self.assertFalse(q.adapter.ask('codex','text')['dispatchStarted'])
            run.assert_not_called()
            del os.environ['OPENAI_BASE_URL']
            run.side_effect = q.adapter.subprocess.TimeoutExpired('codex',180)
            rec = q.adapter.ask('codex','text')
            self.assertTrue(rec['dispatchStarted'])
            self.assertFalse(rec['ok'])
            run.assert_called_once()
            self.assertIn('model_providers.private.base_url="'+url+'"',run.call_args.args[0])
            self.assertNotIn(url,json.dumps(rec))


if __name__ == '__main__':
    unittest.main()
