"""Contract tests for source-derived edits. No model or reviewer is involved."""
from unittest import TestCase

from .collection_author import assemble, blueprint


class References(TestCase):
    def setUp(self):
        self.anchors = {"append":(1,23), "track":(1,25), "click":(2,3)}
        self.source = {
            (1,11): "const shelf = useShelf(visible, user);",
            (1,23): '...notes.map((w) => ({ type: "note" as const, uid: w.slug, caption: w.name, tab: "library" as const })),',
            (1,25): "}, [notes]);",
            (2,2): "ui.results.map(hit => (",
            (2,3): "onClick={() => {",
            (3,1): "const {books, refresh} = ui.shelf;",
            (3,2): "if (!ui.visible) return null;",
            (3,3): 'const all = books.filter(b => b.phase === "stored");',
            (3,4): 'const held = books.filter(b => b.phase === "loaned");',
            (3,5): 'ui.show({type: "book", uid: b.isbn});',
            (3,6): 'ui.display("reading");',
            (3,7): '<b>{b.heading}</b>',
        }

    def form(self):
        return blueprint(tuple(self.anchors),self.anchors,self.source)

    def test_unrelated_contract(self):
        spec = self.form()
        choice = dict(label="heading",include="loaned",section="library",open=spec["options"]["open"][0])
        edits = assemble(spec,choice)
        self.assertIn('visible ? shelf.books.filter(b => b.phase === "loaned")',edits["rows"])
        self.assertIn("uid: b.isbn, caption: b.heading",edits["rows"])
        self.assertEqual(edits["dependencies"],"visible, shelf.books")
        self.assertIn('ui.show({type: "book", uid: hit.uid}); ui.display("reading"); return;',edits["open"])
        for rejected in ({"include":"gone"}, {"label":"secret"}, {"open":"run()"}, {"section":"unknown"}):
            self.assertRaises(ValueError,assemble,spec,dict(choice,**rejected))

    def test_ambiguous_or_missing_evidence_has_no_blueprint(self):
        for key in ((3,2),(3,5),(1,11),(2,2),(3,7)):
            prior = self.source.pop(key)
            self.assertIsNone(self.form())
            self.source[key] = prior
        self.source[3,8] = "if (!ui.another) return null;"
        self.assertIsNone(self.form())
