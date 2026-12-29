"""In-memory replay invariants. No ledger writes, proposal requests, model or signing calls."""
from pathlib import Path
import unittest
from unittest.mock import Mock

from proposal_audit import check_units, encode, replay_result


class ReworkTests(unittest.TestCase):
    wish = "写愿望时提示剩余量"
    feedback = "复现时看见的是另一个控件，但不要改动它。"

    def setUp(self):
        self.first = dict(selection=dict(entry=2, subject="愿望"),
                          understanding=self.wish, edits=["first"])
        self.prior = encode([self.first, dict(decision="revise", reason=self.feedback)])
        self.propose = Mock(return_value=dict(self.first, edits=["second"]))
        self.read = Mock()

    def run_round(self, version, n, feedback, prior):
        return replay_result(self.propose, self.wish, {}, self.read, version, n, feedback, prior)

    def test_initial_and_legacy_do_not_receive_previous_keyword(self):
        for version in range(1, 13):
            self.run_round(version, 1, "", None)
            self.propose.assert_called_with(self.wish, {}, self.read, version=version, feedback="")
            if version < 12:
                self.run_round(version, 2, self.feedback, self.prior)
                self.propose.assert_called_with(self.wish, {}, self.read, version=version, feedback=self.feedback)

    def test_reuse_only_reconstructed_intent(self):
        self.run_round(12, 2, self.feedback, self.prior)
        self.propose.assert_called_once_with(self.wish, {}, self.read, version=12, feedback=self.feedback,
                                             previous=self.first)
        self.assertIsNot(self.propose.call_args.kwargs["previous"], self.first)

    def test_generic_replay(self):
        del self.first["selection"]
        prior = encode([self.first, dict(decision="revise", reason=self.feedback)])
        self.run_round(12, 2, self.feedback, prior)
        self.propose.assert_called_once_with(self.wish, {}, self.read, version=12, feedback=self.feedback)

    def test_unknown_or_unapproved_feedback_stops_before_replay(self):
        approved = encode([self.first, dict(decision="pass", reason=self.feedback)])
        for args in [(1, self.feedback, None), (2, self.feedback, None), (2, self.feedback, approved),
                     (2, self.feedback + " ", self.prior), (3, self.feedback, self.prior)]:
            with self.assertRaises(ValueError):
                self.run_round(12, *args)
        self.propose.assert_not_called()
        self.read.assert_not_called()

    def test_reject_changed_intent_and_unchanged_rework(self):
        for update in [dict(selection={"entry": 1}), dict(understanding=self.feedback), dict(edits=["first"])]:
            self.propose.return_value = {**self.first, "edits": ["second"], **update}
            with self.assertRaises(ValueError):
                self.run_round(12, 2, self.feedback, self.prior)

    def test_v16_through_v18_require_selection_of_subject_from_original_wish(self):
        selected = dict(entry=1, subject="愿望", understanding="写愿望")
        self.propose.return_value = dict(selection=selected, understanding="写愿望", edits=["second"])
        for v in (16, 17, 18):
            self.run_round(v, 2, self.feedback, self.prior)
        with self.assertRaises(ValueError):
            self.run_round(15, 2, self.feedback, self.prior)
        for change in [dict(entry=True), dict(subject=""), dict(subject="控件"), dict(understanding="其他")]:
            self.propose.return_value["selection"] = {**selected, **change}
            for v in (16, 17, 18):
                with self.assertRaises(ValueError):
                    self.run_round(v, 2, self.feedback, self.prior)

    def test_fixed_button_source_and_rework(self):
        import subprocess
        from proposal_audit import BASE, HERE
        path = "src/stage-e-genui/v9/DiscussionSheet.tsx"
        files = {path:subprocess.check_output(["git", "show", BASE+":"+path], cwd=HERE).decode()}
        wish = (HERE/"blind4"/"wish.txt").read_text()
        selected = dict(subject="加入比较", button=dict(path=path, line=148), understanding="解释")
        first = dict(selection=selected, understanding="解释", preflight="clean", edits=["first"])
        prior = encode([first, dict(decision="revise", reason=self.feedback)])

        def second(result):
            self.propose.return_value = result
            return replay_result(self.propose, wish, files, self.read, 19, 2, self.feedback, prior)

        changed = dict(first, edits=["second"])
        self.assertEqual(second(changed), changed)
        with self.assertRaises(ValueError):
            second(first)
        for wrong in [dict(subject="取消"), dict(button=dict(path=path, line=147)),
                      dict(button=dict(path="elsewhere.tsx", line=148)), dict(entry=14)]:
            with self.assertRaises(ValueError):
                second(dict(changed, selection={**selected, **wrong}))
        files[path] = files[path].replace("busy || blocked", "busy")
        with self.assertRaises(ValueError):
            second(changed)

    def test_open_edit_transition_must_bind_the_original_revise_field(self):
        import subprocess
        from proposal_audit import BASE, HERE
        path = "src/stage-e-genui/v9/DiscussionSheet.tsx"
        files = {path:subprocess.check_output(["git", "show", BASE+":"+path], cwd=HERE).decode()}
        wish = (HERE/"blind5"/"wish.txt").read_text()
        target = dict(path=path,line=143,component="Editor",tag="textarea")
        selected = dict(subject="修改想法",editor=target,understanding="继续")
        first = dict(selection=selected,understanding="继续",preflight="clean",edits=["first"])
        prior = encode([first,dict(decision="revise",reason=self.feedback)])
        def attempt(result):
            self.propose.return_value = result
            cases = [replay_result(self.propose,wish,files,self.read,v,2,self.feedback,prior) for v in (21,20)]
            self.assertEqual(cases[0],cases[1])
            return cases[0]
        changed = dict(first,edits=["second"])
        self.assertEqual(attempt(changed),changed)
        with self.assertRaises(ValueError):
            attempt(first)
        for diff in [dict(path="Other.tsx"),dict(line=124),dict(component="DiscussionSheet"),dict(tag="input")]:
            wrong = dict(selected, editor=dict(target,**diff))
            with self.assertRaises(ValueError):
                attempt(dict(changed,selection=wrong))
        with self.assertRaises(ValueError):
            attempt(dict(changed,selection=dict(selected,subject="仅讨论")))
        files[path]=files[path].replace('kind === "revise" ? note.text', 'kind === "revise" ? ""')
        with self.assertRaises(ValueError):
            attempt(changed)

    def test_collection_checks_rendered_title_and_full_list(self):
        import subprocess
        from proposal_audit import BASE,HERE,check_collection
        path = "src/stage-e-genui/v9/"
        names = [path+n for n in ("Wishes.tsx","SpaceViews.tsx")]
        files = {k:subprocess.check_output(["git","show",BASE+":"+k],cwd=HERE).decode() for k in names}
        wish = (HERE/"blind6/wish.txt").read_text()
        target = dict(component="WishList",line=123,path=names[0],field="text")
        def check(**args):
            value = dict(understanding="筛选",subject="搜索框",collection=dict(target,**args))
            check_collection(wish,files,dict(selection=value,understanding="筛选",preflight="clean"))
        check()
        for swap in (dict(component="ShellChrome"),dict(line=113),dict(field="selected"),dict(path=names[1])):
            with self.assertRaises(ValueError):
                check(**swap)
        files[names[1]]=files[names[1]].replace("m={m} recent","m={m}")
        with self.assertRaises(ValueError):
            check()

    def test_list36_keeps_its_own_locations(self):
        import subprocess
        from proposal_audit import LIST36_BASE,HERE,check_collection
        path="src/stage-e-genui/v9/"
        names=subprocess.check_output(["git","ls-tree","-r","--full-tree","--name-only",LIST36_BASE,path],cwd=HERE,text=True).splitlines()
        self.assertEqual(len(names),36)
        files={k:subprocess.check_output(["git","show",LIST36_BASE+":"+k],cwd=HERE).decode() for k in names}
        target=dict(component="WishList",line=142,path=path+"Wishes.tsx",field="text")
        wish=(HERE/"blind6/wish.txt").read_text()
        value=dict(understanding="筛选",subject="搜索框",collection=target)
        result=dict(understanding="筛选",selection=value,preflight="clean")
        check_collection(wish,files,result)
        target["line"]=123
        with self.assertRaises(ValueError):
            check_collection(wish,files,result)

    def test_key_binding_two_original_files(self):
        import subprocess
        from proposal_audit import BASE,HERE,check_key_action
        view="src/stage-e-genui/v9/ShellChrome.tsx"
        state="src/stage-e-genui/v9/useMuseV9State.ts"
        files={k:subprocess.check_output(["git","show",BASE+":"+k],cwd=HERE).decode() for k in (view,state)}
        wish=(HERE/"blind7/wish.txt").read_text()
        target=dict(component="ShellChrome",line=60,path=view)
        value=dict(understanding="焦点",subject="菜单与对话",operation="恢复",action=target)
        result=dict(understanding="焦点",selection=value,preflight="clean")
        check_key_action(wish,files,result)
        for diff in (dict(line=61),dict(path=state),dict(component="Elsewhere")):
            with self.assertRaises(ValueError):
                check_key_action(wish,files,dict(result,selection=dict(value,action=dict(target,**diff))))
        files[state]=files[state].replace("Escape","OtherKey")
        with self.assertRaises(ValueError):
            check_key_action(wish,files,result)

    def test_only_current_calls_in_order(self):
        calls = [dict(unit=f"proposal-2-{n}") for n in (1, 2)]
        files = [Path(c["unit"]) for c in calls]
        check_units(2, 2, calls, files)
        for batch, paths in [(calls[::-1], files), ([dict(unit="proposal-1-1"), calls[1]], files),
                             (calls, files + [Path("proposal-2-3")]), (calls, files[:1]), ([], [])]:
            with self.assertRaises(ValueError):
                check_units(2, len(batch), batch, paths)


if __name__ == "__main__":
    unittest.main()
