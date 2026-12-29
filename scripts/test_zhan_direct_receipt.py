"""python -IB scripts/test_zhan_direct_receipt.py /path/to/zhan-project

Use an installed desktop, its actual worker and temporary identities. Do not
call a model, impersonate an independent reviewer or accept a delivery.
"""
from pathlib import Path
import runpy
import sys
from time import monotonic, sleep
import unittest
from unittest.mock import patch


@unittest.skipUnless(__name__=="__main__","requires an explicit installation")
class DirectReceipt(unittest.TestCase):
    def setUp(self):
        self.assertTrue(seal.intact(full=True))
        self.t = qa.FollowUps()
        self.addCleanup(self.t.doCleanups)
        self.t.setUp()
        self.w = self.t.w
        self.call = self.w.call
        self.note = self.t.idea()

    def offer(self, key=None):
        desk = self.call(qa.DESK)["projectShelf"]
        self.assertEqual(desk["mode"],"personal")
        body = dict(session=desk["session"],topicId=self.note["id"],revision=self.note["revision"])
        if key is None:
            body["form"] = self.w.form
            offer = self.call(PATH+"prepare",body)
            body["contents"] = self.w.contents
        else:
            body["id"] = key
            offer = self.call(PATH+"preview",body)
        self.assertIs(offer["creating"],key is None)
        self.assertEqual(offer["text"],self.note["text"])
        self.assertRegex(offer["receivePreview"],r"^[0-9a-f]{64}\Z")
        self.assertNotEqual(offer["project"]["preview"],offer["receivePreview"])
        return offer["project"],dict(body,receive=True,preview=offer["receivePreview"])

    def send(self,body,*,failed=False):
        verb = "open" if "id" in body else "create"
        count = len(self.w.servers)
        view = self.w.switch("commissions/engineering/"+verb,body,"personal")["projectShelf"]
        # Never publish or serve a transitional project in the browser.
        self.assertEqual(len(self.w.servers),count+1)
        self.assertNotEqual(body["session"],view["session"])
        self.assertNotIn("focusGoal",view)
        self.assertIs(view.get("unavailable",False),failed)
        if not failed:
            self.assertIs(view["watch"],True)
        journal = self.w.servers[-1].desktop_turn.continuations.journal
        if not journal.entries():
            self.assertNotIn("watch",view)
        return journal

    def wait(self,key,size,phase="waiting"):
        until = monotonic()+120
        while True:
            state = self.call(LIST)
            self.assertEqual(state["blocked"],0)
            item, = state["items"]
            self.assertEqual(item["id"],key)
            self.assertEqual(item["orders"],size)
            if item["phase"] not in ("queued","working") or monotonic()>until:
                self.assertEqual(item["phase"],phase,item)
                return item
            sleep(.35)

    def test_confirm_once_and_stop_after_restart(self):
        plan,body = self.offer()
        normal = dict(body,preview=plan["preview"])
        for bad in (normal, {k:v for k,v in body.items() if k!="receive"},
                    dict(body,receive=1),dict(body,receive=False),dict(body,relay=True),
                    dict(body,orders=2),dict(body,preview="0"*64)):
            self.call(PATH+"create",bad,status=409)
        self.assertEqual(self.call(qa.SHELF)["items"],[])
        journal = self.send(body)
        key = plan["id"]
        current = self.wait(key,1)
        self.assertEqual(journal.current(key).revision,current["revision"])
        self.t.inspect(key,1)
        self.call(PATH+"create",body,status=409)
        self.w.stop()
        self.w.start()
        self.assertEqual(self.wait(key,1)["revision"],current["revision"])
        session = self.call(qa.DESK)["projectShelf"]["session"]
        self.call(LIST+"/stop",dict(session=session,id=key,revision=current["revision"]))
        self.wait(key,1,"stopped")
        self.t.inspect(key,1)
        item,=self.call(qa.FOLLOW+"?view=progress")["items"]
        self.assertEqual(item["phase"],"stopped")
        self.assertEqual(item["progress"],dict(step="author",round=1))
        self.wait(key,1,"stopped")

    def existing(self):
        key = self.t.create()
        goal = self.t.order()
        self.t.back()
        data = self.t.projects[key][1]
        return key,goal,data

    def test_original_order_and_new_one_form_one_batch(self):
        key,gid,data = self.existing()
        first = pc.mandates(data)[gid]
        self.note = self.t.idea(qa.OTHER)
        plan,body = self.offer(key)
        self.assertEqual(plan["remaining"],1)
        self.call(PATH+"open",dict(body,preview=plan["preview"]),status=409)
        journal = self.send(body)
        self.wait(key,2)
        self.assertEqual(journal.current(key).orders,2)
        orders = pc.mandates(data)
        self.assertEqual(len(orders),2)
        self.assertEqual(orders[gid],first)
        self.assertEqual(len(self.call(qa.FOLLOW)["items"]),2)
        self.t.inspect(key,0)

    def test_same_words_link_to_one_unchanged_order(self):
        key,gid,data = self.existing()
        first = pc.mandates(data)
        self.note = self.t.idea()
        _,body = self.offer(key)
        self.send(body)
        self.wait(key,1)
        self.assertEqual(pc.mandates(data),first)
        self.assertEqual(list(first),[gid])
        self.assertEqual(len(self.call(qa.FOLLOW)["items"]),2)
        self.t.inspect(key,1)

    def test_old_grant_cannot_include_a_newer_note(self):
        key,gid,data = self.existing()
        first = pc.mandates(data)
        self.note = self.t.idea(qa.OTHER)
        _,body = self.offer(key)
        self.t.change(self.note,"revise",text="更换这次修改的范围")
        self.call(PATH+"open",body,status=409)
        self.assertEqual(pc.mandates(data),first)
        self.assertNotIn("watch",self.call(qa.DESK)["projectShelf"])
        self.t.inspect(key,1)

    def test_stop_invalidates_the_second_preview_before_charging(self):
        first,body = self.offer()
        key = first["id"]
        journal = self.send(body)
        row = self.wait(key,1)
        self.note = self.t.idea(qa.OTHER)
        plan,old = self.offer(key)
        self.call(LIST+"/stop",dict(session=old["session"],id=key,revision=row["revision"]))
        self.call(PATH+"open",old,status=409)
        self.assertEqual(journal.current(key).phase,"stopped")
        self.t.inspect(key,1)
        current,fresh = self.offer(key)
        self.assertEqual(current["preview"],plan["preview"])
        self.assertNotEqual(old["preview"],fresh["preview"])
        self.send(fresh)
        self.wait(key,2)
        self.t.inspect(key,0)

    def test_journal_unavailable_still_allows_original_and_unrelated_project(self):
        other = self.t.create("另一工程")
        self.t.back()
        self.w.form["title"] = "首批收件"
        plan,body = self.offer()
        with patch.object(pc,"_new_file",side_effect=OSError("interrupted first journal")):
            journal = self.send(body,failed=True)
        self.assertFalse(journal.exists())
        key = plan["id"]
        self.assertEqual(len(self.call(qa.FOLLOW)["items"]),1)
        original = self.w.switch("reopen",self.t.inspect(key,1),"project")
        goal, = original["workspaces"]
        self.t.check_goal(goal["id"],self.note["text"])
        self.t.back()
        sibling = self.w.switch("reopen",self.t.inspect(other,2),"project")
        self.assertEqual(sibling["workspaces"],[])
        self.t.back()
        self.t.inspect(key,1)
        self.assertFalse(journal.exists())

    def test_project_withdrawn_after_opening_does_not_spend_one_slot(self):
        plan,body = self.offer()
        submit = commission.submit
        attempted = []
        def withdraw(current,prior):
            flag = prior.data/"work/DELIBERATIONS_REVOKED"
            attempted.append(prior.plan["id"])
            flag.touch(exist_ok=False)
            try:
                return submit(current,prior)
            finally:
                flag.unlink()
        with patch.object(commission,"submit",withdraw):
            journal = self.send(body,failed=True)
        self.assertEqual(attempted,[plan["id"]])
        self.assertFalse(journal.exists())
        self.assertFalse(self.call(qa.FOLLOW)["items"])
        self.t.inspect(plan["id"],2)

    def reappoint(self,manager):
        old = manager.assigned_team()["engineering"]
        member = old["holder"]
        for action,extra in (("release",{}),("appoint",dict(seatId=old["seat"]))):
            version = office(manager.registry,member)["version"]
            change_office(manager.registry,member,dict(action=action,version=version,
                          requestId="test-"+action,**extra),authorize=manager.check)
        new = manager.assigned_team()["engineering"]
        self.assertEqual(new["holder"],member)
        self.assertNotEqual(new["term"],old["term"])

    def test_first_use_does_not_grant_a_later_appointment(self):
        plan,body = self.offer()
        submit = commission.submit
        changed = []
        def turn(current,prior):
            self.reappoint(current.host.changes)
            changed.append(prior.plan["id"])
            return submit(current,prior)
        with patch.object(commission,"submit",turn):
            journal = self.send(body,failed=True)
        self.assertEqual(changed,[plan["id"]])
        self.assertFalse(journal.exists())
        self.assertFalse(self.call(qa.FOLLOW)["items"])
        self.t.inspect(plan["id"],2)

    def test_previous_pending_term_disallows_combined_choice(self):
        key = self.t.create()
        self.t.order()
        self.reappoint(self.w.servers[-1].stage_e_project_host.changes)
        self.t.back()
        desk = self.call(qa.DESK)["projectShelf"]
        note = self.t.idea(qa.OTHER)
        body = dict(session=desk["session"],id=key,topicId=note["id"],revision=note["revision"])
        view = self.call(PATH+"preview",body)
        self.assertNotIn("receivePreview",view)
        self.call(PATH+"open",dict(body,receive=True,preview=view["project"]["preview"]),status=409)
        self.t.inspect(key,1)

    def test_last_check_failure_keeps_order_without_reissuing(self):
        plan,body = self.offer()
        key = plan["id"]
        checks = []
        snapshot = cp.Supervisor._snapshot
        def unavailable(service):
            checks.append(service.booked)
            if len(checks)==2:
                raise OSError("injected final read failure")
            return snapshot(service)
        with patch.object(cp.Supervisor,"_snapshot",unavailable):
            journal = self.send(body,failed=True)
        self.assertEqual(checks,[key,key])
        self.assertIsNone(journal.current(key))
        self.assertEqual(len(self.call(qa.FOLLOW)["items"]),1)
        self.call(PATH+"create",body,status=409)
        desk = self.w.switch("reopen",self.t.inspect(key,1),"project")
        self.assertEqual(len(desk["workspaces"]),1)
        self.t.check_goal(desk["workspaces"][0]["id"],self.note["text"])
        self.assertIsNone(journal.current(key))
        # Use the original project's separate permission. Never resend.
        next_offer = self.call(qa.SHELF+"/continuation")["offer"]
        self.assertTrue(next_offer["relay"])
        self.w.switch("continue",dict(session=desk["projectShelf"]["session"],
                            preview=next_offer["preview"],relay=True),"personal")
        self.wait(key,1)
        self.t.inspect(key,1)


if __name__=="__main__":
    if not sys.flags.isolated or len(sys.argv)<2:
        raise SystemExit(__doc__)
    root=Path(sys.argv.pop(1)).resolve(strict=True)
    app=runpy.run_path(str(root/"start.py"))
    seal=app["boot"]()
    from stage_e import project_continuation as pc, continued_projects as cp
    from stage_e import project_commission as commission
    from members.office import change_office, office
    from stage_e.planner import REPO
    assert REPO==seal.root==root
    print("installed",seal.identity(),flush=True)
    fixture=runpy.run_path(str(Path(__file__).with_name("test_zhan_commission_relay.py")))["fixture"]
    loop=fixture("test_workspace_switch")
    loop.WorkspaceSwitch.installed=(app,seal)
    qa=fixture("test_idea_authority_qa")
    PATH=qa.SHELF+"/commissions/engineering/"
    LIST=qa.SHELF+"/continuations"
    unittest.main(verbosity=2)
