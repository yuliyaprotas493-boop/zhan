"""Compiler-backed scene neighborhoods on synthetic and published sources only."""
from unittest import TestCase, mock

from . import ts_preflight as tool
from .surface_map import locate
from .test_surface_map import snapshot
from .ui_context import expand


PANEL = """export function Gallery({photos}) {
  const [marked, mark] = useState(false);
  const available = photos.filter(item => item.visible);
  const unrelated = 42;
  const choose = () => mark(!marked);
  return <section>
    <header><h2>图片集</h2></header>
    {available.map((entry) => (
      <article key={entry.id}>{entry.title}</article>
    ))}
    <div>
      <button
        onClick={choose}>切换</button>
      <button disabled={!available.length}>预览</button>
    </div>
    <aside><button>其他业务</button></aside>
  </section>;
}"""


class Neighborhood(TestCase):
    def test_public_snapshot(self):
        files = snapshot("87f44477a7b50bc913c79439b01b572b52e7801b")
        with tool.inspection_scope():
            for caption,wanted,excluded in [
                ("主题",{254,256,261,265},{193,269,275}),
                ("查看全部想法",{135,137,141,157,158,171,172,174},{111,150}),
                ("搜索想法标题",{129,130,144,145,146,149},{157,172}),
            ]:
                scene = next(s for s in locate(files,caption) if s["label"]==caption)
                rows = expand(files,scene)
                self.assertTrue(rows,caption)
                self.assertTrue(all((r["path"],r["component"])==(scene["path"],scene["component"]) for r in rows))
                used = {n for r in rows for n in range(r["first"],r["last"]+1)}
                self.assertTrue(wanted <= used, (caption,rows))
                self.assertFalse(used & excluded)

    def test_local_bindings_and_bounds(self):
        files = {"photos.jsx":PANEL}
        scene = dict(path="photos.jsx",component="Gallery",kind="action",label="切换",first=12,last=13)
        with tool.inspection_scope(), mock.patch.object(tool.subprocess,"run",wraps=tool.subprocess.run) as run:
            rows = expand(files,scene)
            self.assertEqual({r["first"] for r in rows},{2,3,5,12,14})
            self.assertEqual(rows[:2],expand(files,scene,limit=2))
            self.assertEqual(len(rows),len({(r["first"],r["last"]) for r in rows}))
            title = dict(scene,kind="text",label="图片集",first=7,last=7)
            self.assertTrue(any((r["kind"],r["first"],r["last"])==("list",8,10) for r in expand(files,title)))
            self.assertEqual(expand(files,dict(scene,label="预览")),[])
            self.assertEqual(expand(files,dict(scene,component="Wrong")),[])
            self.assertEqual(expand(files,dict(scene,first=11)),[])
            self.assertEqual(run.call_count,1)
        shadow = PANEL.replace("onClick={choose}","onClick={choose => choose()}")
        self.assertFalse(any(r["kind"]=="handler" for r in expand({"photos.jsx":shadow},scene)))

    def test_fail_closed(self):
        scene = dict(path="s.tsx",component="Widget",kind="action",label="观察",first=2,last=2)
        button = "<button>观察</button>"
        for source in [button+button, "<div hidden>"+button+"</div>",
                       '<main aria-hidden="true">'+button+'</main>', '<div className="sr-only">'+button+'</div>',
                       '<input type="hidden"/>'+button, '<button title="'+"x"*600+'">观察</button>']:
            self.assertEqual(expand({"s.tsx":"function Widget(){return <>\n"+source+"\n</>;}"},scene),[])
        with mock.patch.object(tool,"inventory",side_effect=ValueError):
            self.assertEqual(expand({"s.tsx":button},scene),[])
