from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent/"blind8"))
from localui import session,expect
with session(sys.argv[1]) as p:
    p.set_viewport_size({"width":320,"height":844})
    seen=[];writes=[]
    p.on("dialog", lambda d:(seen.append(d.type),d.dismiss()))
    p.on("request", lambda r:writes.append(r.method) if r.method!="GET" else None)
    tap=lambda t:p.get_by_role("button",name=t,exact=True).tap()
    tap("说说我的想法")
    p.get_by_role("textbox").fill("散步")
    tap("仅讨论")
    tap("添加做法")
    p.get_by_role("textbox").fill("河边")
    tap("取消")
    tap("添加做法")
    p.get_by_role("textbox").fill("山间")
    tap("加入比较")
    tap("补材料")
    tap("取消")
    tap("补材料")
    field=p.get_by_role("textbox",name="材料出处")
    field.fill("测试")
    field.fill("")
    tap("取消")
    tap("补材料")
    assert not seen
    role=p.get_by_role("combobox",name="这份材料的作用")
    role.select_option(label="需要警惕的问题")
    tap("取消")
    expect(role).to_have_value("challenge")
    assert seen==["confirm"] and writes==["POST","POST"]
    print("320 unchanged, cleared, other editors silent. Changing role alone prompts and preserves the value. Zero extra writes.")
