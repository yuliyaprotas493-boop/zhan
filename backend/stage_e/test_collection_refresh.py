"""Source-based lifecycle checks, independent of a particular application."""
from unittest import TestCase

from .collection_refresh import attach,render
from .interaction_map import Control


class ScopedRead(TestCase):
    def setUp(self):
        self.paths = {1:"lib/index.ts",2:"view.tsx",3:"lib/catalog.ts"}
        self.files = {"lib/index.ts": 'import { useEffect, useState } from "react";\nimport { useBooks } from "./catalog";',
                      "view.tsx": '{ui.panel === "picker" ? (\n<input type="search" />',
                      "lib/catalog.ts": '''
export function useBooks(reader: Client, changed: number, active: boolean) {
  const [rows, setRows] = useState<Book[]>([]);
  const reload = useCallback(() => {
    if (!reader || !active) return;
    const v = ++epoch.current;
    reader.list().then(r => {if (v===epoch.current) setRows(r);}).catch(() => setRows([]));
  }, [reader, active]);
  return { rows, reload };
}
'''}
        self.anchors = {"a":(1,7),"b":(1,9),"c":(1,10),"d":(1,15)}
        self.lines = {(1,7):'const shelf = useBooks(permit, updated, panel === "home" && (tab === "main"));',
                      (1,9):'  const entries = useMemo(() => {',(1,10):'if (!phrase) return [];'}
        self.form = dict(collection="shelf.rows",guard="permit",options=dict(open=['ui.focus(row.id)']))
        self.row = Control(2,2,2,"search","word")

    def read(self):
        return attach(self.paths,self.files,self.row,["d"],self.anchors,self.lines,self.form)

    def test_reuses_read_only_hook_and_cleans_up_when_view_changes(self):
        scope = self.read()
        condition, effect = render(scope,"1500")
        self.assertIn('|| panel === "picker"',condition["code"])
        self.assertIn('!permit || !phrase',effect["code"])
        self.assertIn("window.setInterval(shelf.reload, 1500)",effect["code"])
        self.assertIn("window.clearInterval(timer)",effect["code"])
        self.assertRaises(ValueError,render,scope,"1")

    def test_no_new_periodic_action_for_unrecognized_or_live_reader(self):
        original = self.files["lib/catalog.ts"]
        for old,new in [('reader.list()', 'reader.save()'), ('setRows([])','setRows(cached)'),
                        ('const v','reader.subscribe(listener); const v'),('const v','reader.send(); const v'),
                        ('if (!reader || !active)','if (!active)')]:
            self.files["lib/catalog.ts"] = original.replace(old,new)
            self.assertIsNone(self.read())
        self.files["lib/catalog.ts"] = original
        self.files["view.tsx"] = "<input />"
        self.assertIsNone(self.read())
