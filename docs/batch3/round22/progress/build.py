"""Build a standalone status page. Strictly read archived screenshots and metrics."""
import argparse
from base64 import b64encode
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import re
import runpy


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def read(path):
    return json.loads(path.read_bytes())


def require(value, reason):
    if not value:
        raise ValueError(reason)


def build():
    summary = read(HERE / "status.json")
    images = {}
    def photo(key, path, alt, expected=None):
        data = path.read_bytes()
        if expected is not None:
            require(sha256(data).hexdigest() == expected, "截图与记录不一致")
        require(data[:8] == b"\x89PNG\r\n\x1a\n","不是 PNG")
        w,h = (int.from_bytes(data[n:n+4], "big") for n in (16,20))
        images[key] = (f'<img alt="{escape(alt)}" width="{w}" height="{h}" '
                       f'src="data:image/png;base64,{b64encode(data).decode()}">')
    for tag,label,caption in (("old","3cecc53","旧版"),("current","ffdac9f","新版")):
        folder = ROOT/"comparison"/label
        index = read(folder/"index.json")
        require(index["revision"].startswith(label) and index["outside"]==0 and
                (index["inputLength"],index["expectedRemaining"])==(26,998),"对照版本或输入不一致")
        for k,title in (("menu","搜索木棉"),("count","输入含表情的想法"),("continue","重开后看两条做法")):
            if k=="continue" and tag=="old":
                continue
            photo(tag+"_"+k, folder/(k+".png"), caption+title, index["images"][k])
    later = ROOT.parent/"round23"
    totals = []
    for folder, key, count, signatures in (("key27","keyboard",32,5),("discard28","discard",36,1),
                                          ("fold35","fold",36,1),("show35","show",36,1),("ctrl35","ctrl",36,1),
                                          ("copy36","copy",36,1),("arrow36","arrow",36,1)):
        d = (ROOT if key in ("keyboard","discard") else later)/folder
        item = read(d/"export390.json")
        other = read(d/"export1366.json")
        proof = json.JSONDecoder().raw_decode((d/"proof-verify.log").read_text())[0]
        require(item["files"]==other["files"] and proof["trial"]==item["trial"]==other["trial"]
                and proof["reviewSignatures"]==signatures, "下载记录和签署材料无法对应")
        for row in (item,other):
            require(row["originals"]==count and row["restored"] and row["rehearsal"] and
                    row["ownerAccepted"] is False and row["outside"]==0 and
                    sorted(row["changed"])==sorted(v["path"] for v in proof["files"]), "交付证据不完整")
        photo(key,d/"delivery.png","交付前的原始任务详情，尚未签收")
        if d.parent == later:
            budget = read(d/"budget.json")
            totals.append(budget["totals"]["spent"])
            require(budget["goal"]==proof["goal"] and proof["evidence"] and
                    budget["totals"]["settled"]==2 and budget["ownerAcceptance"] is False
                    and proof["package"]==item["files"]["changes.zip"], "独审版本或结算不符")
    require(sum(totals[:3])==664 and sum(totals[3:])==439, "已知题用量不符")
    fold=later/"fold35"
    before,after=(read(fold/name/"waiting.json") for name in ("before-restart","after-restart"))
    require(before["width"]==390 and dict(before,width=1366)==after and before["trial"]==read(fold/"export390.json")["trial"] and
            before["tokens"]==227 and not before["written"] and not before["accepted"],"等候阶段发生变化")
    photo("waiting",fold/"before-restart/waiting.png","已收到结论，原始证据未到，未交付")
    work=ROOT.parent/"round24"
    observed=runpy.run_path(str(work/"results.py"))["check"]()
    timings="".join(f'<tr><th scope="row">{escape(r["label"])}</th><td>{r["firstMs"]:,} ms</td>'
                    f'<td>{r["elapsedMs"]:,} ms</td></tr>' for r in observed.values())
    handover = "orders/"+observed["completed"]["goal"]+"/"
    index=read(work/"screens.json")
    for label,source,title in (
            ("order",handover+"submit390/order","一次提交五份交接材料"),
            ("approved",handover+"download390/delivery","独审完成，交付物待用户签收"),
            ("stalled","orders/g-0745526461/pending390/progress","初版停在六成，汇总等待独审"),
            ("ready",handover+"download390/progress","复测版重新打开网页，已可下载"),
            ("idea","workspace/field15/discussion0","复制当前讨论中的原话"),
            ("draft","workspace/field16/after","同一连接刷新后，普通草稿仍在"),
            ("wheel","workspace/field17/1","键盘在轮盘中预选"),
            ("search","workspace/field18/typed","按斜杠进入搜索"),
            ("top","workspace/field19/bottom","名册底部可回到开头"),
            ("excess","workspace/field20/after","已选中超过上限的五个字")):
        photo(label,work/(source+".png"),title,index[source+".png"])
    p = ROOT.parent/"round22-refusal-recheck/5bf0d43"
    scenarios = read(p/"results.json")
    require([r["detailCount"] for r in scenarios]==[0,0,1,0,0] and
            all(r["detailCount"]==r["runtimeFiles"]==r["capsuleCalls"] and r["redispatched"]==0
                and len(r["layouts"])==2 and all(v["maxHorizontalExcess"]==0 for v in r["layouts"])
                for r in scenarios),"回执数量不一致")
    photo("lost",p/"screens/lost-320.png","结果遗失时，详情显示待处理一项，费用待核对")
    metrics = read(ROOT/"paired/metrics.json")
    a,b,c = [metrics[k] for k in ("control","permitted","afterStop")]
    require(a["original"]==b["original"] and a["patch"]==b["patch"] and a["outputs"]==b["outputs"]
            and [len(r["calls"]) for r in (a,b,c)]==[4,3,4]
            and [r["tokens"] for r in (a,b,c)]==[1873,1202,1881] and
            round(100*(1-b["tokens"]/a["tokens"]),1)==35.8,"对照不一致")
    archive = summary["archive"]
    require(re.fullmatch(r"[a-f0-9]{64}", archive) and archive in
            (ROOT/"regression"/("zhan-v9-"+summary["release"]+"-build.log")).read_text(), "当前发行包摘要缺失")
    daily = ROOT/"daily"/"f0451a3"
    kit = read(daily/"index.json")
    require(kit["revision"].startswith(daily.name) and
            len(kit["archive"]) == 64 and kit["archive"] in (daily/(daily.name+"-ux.log")).read_text(),
            "包与试用记录不符")
    for path,checksum in kit["files"].items():
        require(sha256((daily/path).read_bytes()).hexdigest() == checksum, "日常演练归档与记录不符")
    for name,path,alt in (
        ("operators","members/10a-after","有回执的三人、两名暂无回执的成员和七个常设席位"),
        ("operator","members/13-profile-1","核验员的两项任务、协作者和回执"),
        ("short_term","quote/three","三个月时共享单车最低"),
        ("long_term","quote/twelve","十二个月时买车最低"),
        ("reply","discussion/answer","回答后保留的原话和下一问"),
        ("retrieve","discussion/find-list","只记得选择的做法也可找回"),
    ):
        photo(name,daily/(path+".png"),alt)
    route = ROOT.parent/"round22-routing"
    old, new = route/"163f867", route/"09a7439"
    baseline = read(old/"result.json")
    fixed = read(new/"result.json")
    require(baseline["attempt"]["notice"] == baseline["discussion"]["notice"] and
            not any(baseline["checks"].values()) and len(fixed["checks"])==9 and all(fixed["checks"].values()) and
            fixed["tasks"] == fixed["subsequentWrites"] == 0, "未派工提示或实际流转不符")
    photo("unmatched_old",old/"attempt.png","旧版交办未匹配，详情与主动讨论相同",
          "e99a5d317a3119b9606636b37bc07d3289177e273954374bca309b86d13bd95d")
    photo("unmatched",new/"attempt.png","新版说明未派人、不会自动开工，提供可办的事",
          "32f8611aa9fafee5a0d2926d8ed5a386c3afe9f9bfc6f2df3e2a8a0ac7d29eab")
    checks = summary["checks"]
    rows = summary["attempts"]
    done = sum(s["met"] is True for s in checks)
    passed = sum(s["delivered"] is True for s in rows)
    require(len(checks)==10 and len(rows)>=6 and [v["id"] for v in rows]==list(range(3,3+len(rows))) and
            all(type(r["delivered"]) is bool for r in rows),"分母或顺序有误")
    def row(title, body, met):
        mark = "已验证" if met else "待验证"
        return (f'<li class="{"ok" if met else "missing"}"><div><strong>{escape(title)}</strong>'
                f'<p>{escape(body)}</p></div><span>{mark}</span></li>')
    history = ""
    for record in rows:
        n = record["id"]
        d = ROOT.parent/"round22-audit"/f"blind{n}"
        if "wish" in record:
            require(sha256((d/"wish.txt").read_bytes()).hexdigest()==record["wish"],"题面摘要错误")
        outcome = "首试交付" if record["delivered"] else "未交付"
        history += (f'<tr><th scope="row">{escape(record["title"])}</th><td>{outcome}</td>'
                    f'<td>{escape(record["note"])}</td></tr>')
    values = dict(**images, timings=timings, pct=f"{done*10}%", done=str(done), passed=str(passed), count=str(len(rows)),
                  rate=f"{100*passed/len(rows):.0f}%", update=escape(summary["update"]),
                  details=history, checks="".join(row(i["label"],i["note"],i["met"]) for i in checks),
                  release=escape(summary["release"]), next=escape(summary["next"]),
                  current=escape(summary["current"]), sha=archive)
    return re.sub(r"\[\[(\w+)]]",lambda m:values[m[1]],(HERE/"page.html.in").read_text())


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("dest",type=Path)
    out=parser.parse_args().dest
    out.write_text(build(),encoding="utf-8")
    print(sha256(out.read_bytes()).hexdigest(),out.name)
