"""Exercise source selection and code assembly without invoking or impersonating a model."""
import unittest

from .edit_context import related, pack
from .guided_author import _sites, _JOIN, _SINGLE, _validate
from .interaction_map import controls
from .line_author import _apply, _steps


def inspect(files, subject):
    paths = dict(enumerate(sorted(files),1))
    row, = controls(paths,files)
    code,labels,shown = pack(paths,files,*related(paths,files,row,subject),2300)
    return paths,labels,shown,_sites(row,labels,shown)


class VisibleActions(unittest.TestCase):
    def test_each_source_supplies_its_own_limit_and_expression(self):
        for n,field in ((38,"alias"), (117,"caption")):
            filename = field+".tsx"
            note = "{"+field+".length > "+str(n)+" && <small>减少输入</small>}"
            files = {filename:'<input value={'+field+'} />\n'+ note +'\n'}
            paths,labels,shown,sites = inspect(files,"作者")
            self.assertEqual(sites,{_SINGLE:["1:2"]})
            result = _apply(dict(edits=[dict(line="1:2",action="replace",
                      code="<small>{"+field+".length}</small>")]),files,paths,labels,shown)
            self.assertEqual(result[0]["path"],filename)
            self.assertEqual(result[0]["old"],note+"\n")

    def test_multiple_alerts_have_no_implied_target(self):
        files = {"entry.tsx": '<input value={salutation} />\n'
                 '{salutation && <span>姓</span>}\n{!salutation && <span>名</span>}\n'}
        self.assertNotIn(_SINGLE,inspect(files,"姓名")[3])

    def test_list_computation_and_consumer_are_paired_only_with_evidence(self):
        files = {
            "Index.ts": ("const query = keyword.trim();\n"
                "const filteredBooks = useMemo(() => {\n"
                "  if (!query) return [];\n"
                "  const rows = [\n"
                "    ...books.map(a => ({label:a.name})),\n"
                "  ];\n"
                "  return rows.filter(a => a.label.includes(query));\n"
                "}, [books,query]);\n"),
            "Page.tsx": ('<input type="search" value={x.keyword} />\n'
                '{x.filteredBooks.map(b => (\n'
                '<button onClick={() => {\n'
                '   x.show(b);\n'
                '}}>{b.label}</button>\n'
                '))}\n')}
        self.assertNotIn(_JOIN,inspect(files,"杂志")[3])
        files["Magazine.tsx"] = ('<header>杂志</header>\n{titles.map(v => <button\n'
                                '  onClick={() => read(v)}>{v.name}</button>)}\n')
        paths,labels,shown,sites = inspect(files,"杂志")
        self.assertIn(_JOIN,sites)
        self.assertEqual([paths[labels[s][0]] for s in sites[_JOIN]],["Index.ts","Index.ts","Page.tsx"])
        self.assertFalse(any(paths[i]=="Magazine.tsx" for i,n in labels.values()))

    def test_location_echo_must_match_exact_source(self):
        shown = {(1,5):'  const key = "answer";\n'}
        self.assertEqual(_steps({"locations":['1:5|  const key']},shown),["核对 1:5"])
        for line in ("1:5| const key", "1:8|  const key"):
            self.assertRaises(ValueError,_steps,{"locations":[line]},shown)

    def test_no_edit_outside_anchor_or_overlapping_edits(self):
        files = {"sample.ts": "let rate = 5;\n"}
        paths,labels,shown = {1:"sample.ts"},{"1:1":(1,1)},{(1,1):files["sample.ts"]}
        entry = dict(line="1:1",action="before",code="const gap = 20;")
        for edits in ([entry,entry],[dict(entry,line="1:2")],[dict(entry,code="let rate = 5;")]):
            self.assertRaises(ValueError,_apply,dict(edits=edits),files,paths,labels,shown)

    def test_non_javascript_does_not_claim_preflight(self):
        self.assertEqual(_validate([dict(path="a.txt",old="one",new="two")],{"a.txt":"one"}),"unavailable")
