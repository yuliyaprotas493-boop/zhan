"""Two owner tabs in one isolated installation. Only synthetic local questions."""
from hashlib import sha256
import json

from playwright.sync_api import expect


_FIRST = ("沿用旧目录吗？", "旧图需要重画吗？")
_CURRENT = ("章节名是否沿用？", "需要增加附录吗？")
_DRAFT = "本窗口的答复还没有提交。"
_REPLIES = ("沿用章节名。", "增加一页附录。")


def _open(page, label):
    page.get_by_role("button",name="菜单与对话",exact=True).first.click()
    page.get_by_label("搜索工作台").fill(label)
    page.locator(".drawer-results").get_by_text(label,exact=True).first.click()


def _pick(page, titles, *, replace=False):
    # Both versions have two rows, identical source ids and identical timestamps.
    # A listener that watches only the pending count will miss the replacement.
    data=dict(schema="console-attention/v1",tasks=[],channels=[],attention=[
        dict(id=f"q{i}",type="question",title=title,state="open",created_at="2026-12-28T11:00:00Z",
             revision=1 if titles==_FIRST else 2)
        for i,title in enumerate(titles)])
    raw=json.dumps(data,ensure_ascii=False).encode()
    box=page.get_by_role("region",name="接入旧版快照")
    with page.expect_file_chooser() as selected:
        box.get_by_role("button",name="换一批快照" if replace else "选择快照文件").click()
    with page.expect_response(lambda r:r.request.method=="POST" and r.url.endswith("/dialogue/snapshots")) as loaded:
        selected.value.set_files([dict(name="console-attention.json",mimeType="application/json",buffer=raw)])
    assert loaded.value.status==200
    result=loaded.value.json()
    assert result["mode"]=="selected" and result["files"][0]["sha256"]==sha256(raw).hexdigest()
    expect(box).to_contain_text("已核对 1 份原件",timeout=25000)
    return result["stamp"]


def _fold(page, name="待我定"):
    desk=page.get_by_role("region",name="频道记录")
    heading=desk.locator("summary").filter(has_text=name).first
    expect(heading).to_be_visible(timeout=30000)
    if not heading.evaluate("el=>el.parentElement.open"):
        heading.click()
    return desk


def _edit(page, title, text):
    _fold(page).get_by_label(title,exact=True).dblclick()
    page.get_by_label("我的选择").select_option("answer")
    page.get_by_label("我的答复").fill(text)


def _answer(page,index):
    _edit(page,_CURRENT[index],_REPLIES[index])
    with page.expect_response(lambda r:r.url.endswith("/channel-desk/decide")) as saved:
        page.get_by_role("button",name="保存到本机",exact=True).click()
    assert saved.value.status==200
    expect(page.get_by_role("dialog")).to_have_count(0,timeout=25000)


def ownertabs(ui):
    """Never refresh the first tab manually. The second tab owns both file selections."""
    page=ui.p
    assert ui.api("dialogue/snapshots")["mode"]=="none"
    draft_posts=[]
    page.on("request",lambda r:draft_posts.append(True)
            if r.method=="POST" and r.url.endswith("/channel-desk/decide") else None)
    _open(page,"全部想法与裁决")
    inbox=page.locator(".owner-inbox")
    expect(inbox).to_contain_text("当前没有需要你决定的事项",timeout=30000)
    other=ui.ctx.new_page()
    other.set_default_timeout(30000)
    other.on("pageerror",lambda exc:ui.row["errors"].append(type(exc).__name__))
    other.on("dialog",lambda d:d.accept() if d.type=="beforeunload" else d.dismiss())
    try:
        other.goto(page.url,wait_until="commit")
        _open(other,"接入旧版快照")
        first=_pick(other,_FIRST if ui.fresh else _CURRENT)
        if ui.fresh:
            inbox.get_by_role("button",name="频道处置 2").click()
            desk=_fold(page)
            expect(desk.get_by_label(_FIRST[0],exact=True)).to_be_visible()
            ui.shot("attached")
            assert _pick(other,_CURRENT,replace=True)!=first
            expect(_fold(page).get_by_label(_CURRENT[0],exact=True)).to_be_visible(timeout=30000)
            expect(desk).not_to_contain_text(_FIRST[0])
            expect(inbox).to_contain_text("频道处置 2")
            ui.shot("same-count")
            _edit(page,_CURRENT[0],_DRAFT)
            field=page.get_by_label("我的答复")
            assert field.evaluate("el=>document.activeElement===el")
            other.reload(wait_until="commit")
            _open(other,"全部想法与裁决")
            _answer(other,1)
            expect(inbox).to_contain_text("频道处置 1",timeout=30000)
            expect(field).to_have_value(_DRAFT)
            expect(field).to_be_editable()
            expect(page.get_by_role("button",name="保存到本机")).to_be_enabled()
            assert field.evaluate("el=>document.activeElement===el")
            ui.shot("draft-preserved")
            _answer(other,0)
            expect(inbox).to_contain_text("频道处置 0",timeout=30000)
        else:
            expect(_fold(page,"本机处置记录")).to_contain_text(_CURRENT[0])
            expect(inbox).to_contain_text("当前没有需要你决定的事项")
            ui.shot("settled-after-restart")
            assert _pick(other,_FIRST,replace=True)!=first
            expect(inbox).to_contain_text("频道处置 2",timeout=30000)
            _edit(page,_FIRST[0],_DRAFT)
            other.get_by_role("button",name="断开本批").click()
            expect(other.get_by_role("region",name="接入旧版快照")).to_contain_text("已断开",timeout=30000)
        detail=page.get_by_role("dialog")
        expect(detail.get_by_role("alert")).to_be_visible(timeout=30000)
        expect(detail.get_by_role("alert")).to_contain_text("不能再保存")
        expect(detail.get_by_label("我的答复")).to_have_value(_DRAFT)
        expect(detail.get_by_label("我的答复")).not_to_be_editable()
        expect(detail.get_by_role("button",name="保存到本机")).to_be_disabled()
        expect(detail.get_by_role("button",name="复制草稿")).to_be_visible()
        if not ui.fresh:
            expect(detail).not_to_contain_text(_FIRST[0])
        ui.shot("draft-after-decision" if ui.fresh else "draft-after-disconnect")
        detail.get_by_role("button",name="放弃草稿并收起").click()
        expect(detail).to_have_count(0)
        expect(inbox).to_contain_text("当前没有需要你决定的事项",timeout=30000)
        assert ui.api("dialogue/attention")["channels"]==0
        state=ui.api("channel-desk")
        assert not state["attention"] and _DRAFT not in str(state)
        if ui.fresh:
            expect(_fold(page,"本机处置记录")).to_contain_text("本机暂无待定的频道事项")
            assert state["historyCount"]==2 and {r["note"] for r in state["history"]}==set(_REPLIES)
        else:
            assert not state["connected"] and ui.api("dialogue/snapshots")["mode"]=="none"
            expect(page.get_by_text(_FIRST[0],exact=True)).to_have_count(0)
        ui.shot("cleared")
        n=ui.row["posts"].count("channel-desk/decide")
        assert n==(2 if ui.fresh else 0) and not draft_posts
        ui.row.update(localQuestions=True,ownerDecisionPosts=n,staleDraftBlocked=True,
                      equalCountReplacement=ui.fresh,settledAfterRestart=not ui.fresh)
    finally:
        other.close()
