"""Public, hand-picked UI pairs. Measure source retrieval after an explicit choice."""
from stage_e import action_map, edit_spans, source_map, surface_author, ts_preflight
from stage_e.test_surface_map import snapshot

# Fixed second-site opening lines on 87f4447, including long and hidden cases.
CASES = [
    ("记一件事", "仅讨论", "Wishes", 112),
    ("写下想法", "找重复文件", "Wishes", 93),
    ("说说我的想法", "核对交接资料", "Wishes", 91),
    ("打开对话 · 创作 · 脉络", "发送", "AiBook", 195),
    ("下载回退补丁", "下载修改补丁", "DevelopmentDetails", 135),
    ("主题", "密度", "ShellChrome", 269),
    ("发送", "历史", "AiBook", 85),
    ("菜单与对话", "搜索工作台", "ShellChrome", 192),
    ("核对交接资料", "仅讨论", "Wishes", 112),
    ("成员名册", "标准视图", "ShellChrome", 323),
    ("使用 Git 补丁", "下载修改补丁", "DevelopmentDetails", 135),
]


@ts_preflight.inspection_scope()
def measure():
    files = snapshot("87f44477a7b50bc913c79439b01b572b52e7801b")
    assert len(files) == 36
    # The helper parses each unit independently. Read all slot maps once.
    spans = edit_spans.read({p:s for p,s in files.items() if p.endswith((".ts", ".tsx"))})
    for budget in (900, 1660):
        hits = [0, 0]
        costs = [0, 0]
        captions = [0, 0]
        print("budget", budget)
        for first, second, name, line in CASES:
            wish = f"从「{first}」到「{second}」"
            options = surface_author.options(wish, files)
            scene, = [s for s in options.values() if s["label"] == first]
            updated = source_map.connect(files, scene, wish)
            added = updated["related"][len(scene["related"]):]
            assert len(added) <= 3 and source_map._cost(action_map.render(files, added)) <= 360
            values = []
            for i, choice in enumerate((scene, updated)):
                paths, anchors, visible, shown = surface_author._window(
                    files, choice, budget, connected=True, spans=spans)
                if i:
                    assert old.items() <= anchors.items() and original.items() <= visible.items()
                    assert shown.startswith(prefix)
                old, original, prefix = anchors, visible, shown
                target, = [index for index, path in paths.items() if path.endswith("/"+name+".tsx")]
                hit = int((target, line) in anchors.values())
                cost = source_map._cost(shown)
                hits[i] += hit
                captions[i] += int(second in shown)
                costs[i] += cost
                values.append((hit, cost))
            print(first, second, *values)
        print("anchors", hits, "captions", captions, "shown", costs)


if __name__ == "__main__":
    measure()
