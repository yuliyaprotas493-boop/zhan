from concurrent.futures import ThreadPoolExecutor
import tempfile
from unittest import TestCase

from .port import build_port, VERSION


class PortTest(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.refs = {}
        self.deps = {"resolve":self.refs.__getitem__, "store":self.store,
                     "model_family":lambda name: {"m1":"family-one"}.get(name)}
        self.root = tmp.name
        self.port = build_port(root=tmp.name, deps=self.deps)
        self.key = dict(org_id="o", project_id="p", goal_id="g", revision=1, unit_id="u",
                        attempt_id=None, invocation_id=None)
        self.db = self.port.registry("o")
        self.members = []
        for i in (1,2):
            mid = self.db.create_member(f"worker{i}", "engineering")["member_id"]
            self.members.append(mid)
            self.db.activate_member(mid)
            a = self.db.assign_task(mid,"p","g",unit_ref="u",authority_ref="host")
            self.refs[str(i)] = dict(self.key,assignment_id=a["assignment_id"],
                                     runtime_id=f"r{i}",model_id=f"m{i}")
        self.first = dict(member_id=self.members[0],assignment_ref="1",expected_epoch=0)

    def store(self,kind,value):
        self.refs[kind] = value
        return kind

    def ask(self,op,**data):
        return self.port.handle(dict(v=VERSION,key=self.key.copy(),op=op,data=data))

    def test_race_and_reopen(self):
        with ThreadPoolExecutor(2) as pool:
            rows = list(pool.map(lambda _:self.ask("acquire",**self.first),range(2)))
        self.assertEqual(sorted(r["status"] for r in rows),["conflict","ok"])
        g = next(r["data"] for r in rows if r["status"]=="ok")
        self.port = build_port(root=self.root,deps=self.deps)
        self.assertTrue(self.ask("check",**g)["data"]["current"])
        self.assertEqual(self.ask("release",**g)["data"]["state"],"released")
        self.assertEqual(self.ask("acquire",**self.first)["status"],"conflict")
        self.assertEqual(self.ask("acquire",**dict(self.first,expected_epoch=1))["data"]["epoch"],2)

    def test_handoff_and_history(self):
        old = self.ask("acquire",**self.first)["data"]
        new = self.ask("handoff",**old,next_member_id=self.members[1],assignment_ref="2")["data"]
        self.assertEqual(new["epoch"],2)
        self.assertFalse(self.ask("check",**old)["data"]["current"])
        self.assertTrue(self.ask("check",**new)["data"]["current"])
        self.assertEqual(self.ask("release",**old)["status"],"conflict")
        self.key["unit_id"] = None
        history = self.ask("history")["data"]
        self.assertEqual([p["member_id"] for p in history["participants"]], self.members)
        self.assertEqual([p["model_family"] for p in history["participants"]], ["family-one",None])
        self.assertNotIn(old["control_lease_id"],str(history))

    def test_scope(self):
        old = self.ask("acquire",**self.first)["data"]
        for field,value in (("org_id","o2"),("revision",2),("project_id","q"),("goal_id","g2"),("unit_id","v")):
            prior = self.key[field]
            self.key[field] = value
            self.assertFalse(self.ask("check",**old)["data"]["current"])
            self.assertEqual(self.ask("acquire",**self.first)["status"],"denied")
            self.key[field] = prior

    def test_invalid(self):
        self.assertEqual(self.ask("acquire",**dict(self.first,expected_epoch=True))["code"],"INVALID_CONTRACT")
        self.assertEqual(self.ask("handoff")["code"],"INVALID_CONTRACT")
        self.assertEqual(self.port.handle({"v":"bad"})["code"],"INVALID_CONTRACT")
        self.assertEqual(self.ask("acquire",**self.first)["data"]["epoch"],1)
