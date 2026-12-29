"""The desktop may check handoff keys, never preload unrelated material."""
from unittest import TestCase, mock
from . import project_shelf as shelf, test_idea_authority_qa as qa


class PersonalReadScope(TestCase):
    def test_unrelated_source_is_not_read(self):
        t=qa.FollowUps()
        self.addCleanup(t.doCleanups)
        t.setUp()
        first=t.idea()
        other=t.idea(qa.OTHER)
        a=t.create()
        t.order()
        t.back()
        b=t.create("第二工程")
        t.order(qa.OTHER)
        t.back()
        c=t.create("通过工程直接交办")
        t.call("/goals",dict(text=qa.ASK,requestId="direct-one"))
        t.back()
        t.change(other,"visibility",hidePreview=True)
        samples={key:data/"samples" for key,(_,data) in t.projects.items()}
        seen=set()
        original=shelf.read
        def watch(path,*args,**kwargs):
            for key,root in samples.items():
                if path.is_relative_to(root):
                    seen.add(key)
            return original(path,*args,**kwargs)
        with mock.patch.object(shelf,"read",watch):
            t.follow((a,first,False,"recorded"))
        self.assertEqual(seen,{a})
        self.assertNotIn(c,seen)
        self.assertNotIn(b,seen)
        # A direct, explicit shelf inspection still validates every source.
        seen.clear()
        with mock.patch.object(shelf,"read",watch):
            self.assertEqual(len(t.call(qa.SHELF)["items"]),3)
        self.assertEqual(seen,{a,b,c})
