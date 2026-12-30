"""Delivery checks against two real browser windows sharing one encrypted journal."""
from playwright.sync_api import expect


def prioritize(ui):
    first="稍后核对书房桌数"
    second="先核对图书份数"
    if ui.fresh:
        ui.start_chat()
        other=ui.ctx.new_page()
        endpoint=ui.origin+"/api/stage-e/dialogue"
        order=[]
        def observe(r):
            if r.method=="POST" and r.url==endpoint:
                order.append((r.post_data_json["text"],r.post_data_json["requestId"]))
        def inbox():
            ui.tap("历史")
            book=ui.dialog.locator(".org-delivery")
            book.locator("summary").click()
            return book
        try:
            ui.ctx.on("request",observe)
            other.goto(ui.p.url,wait_until="commit")
            other.get_by_role("button",name="BOT",exact=True).first.click()
            other.get_by_role("button",name="和户部对话",exact=True).first.click()
            other.get_by_role("textbox",name="对话草稿").fill(second)
            ui.p.bring_to_front()
            ui.inp.fill(first)
            ui.ctx.set_offline(True)
            expect(ui.p.get_by_role("button",name="存为本机笔记",exact=True)).to_be_enabled()
            ui.tap("存为本机笔记")
            expect(ui.btn("取回草稿")).to_be_visible(timeout=22000)
            other.bring_to_front()
            other.get_by_role("button",name="存为本机笔记",exact=True).first.click()
            expect(other.get_by_role("button",name="取回草稿",exact=True)).to_be_visible(timeout=22000)
            ui.p.bring_to_front()
            book=inbox()
            entries=book.locator(".rc-record")
            expect(entries).to_have_count(2,timeout=25000)
            expect(entries.first).to_contain_text("Muse")
            expect(entries.nth(1)).to_contain_text("户部")
            ui.tap("移到队首",entries.nth(1))
            expect(entries.first).to_contain_text("户部")
            expect(entries.first).to_contain_text("第 1 条")
            ui.shot("promoted")
            ui.tap("暂停投递",entries.nth(1))
            expect(entries.nth(1)).to_contain_text("已暂停")
            ui.shot("held")
            assert not order
            ui.ctx.set_offline(False)
            expect(entries.filter(has_text="户部")).to_contain_text("已送达本机",timeout=35000)
            ui.p.reload(wait_until="commit")
            ui.start_chat()
            book=inbox()
            held=book.locator(".rc-record").filter(has_text="Muse")
            expect(held).to_contain_text("已暂停",timeout=18000)
            assert [text for text,_ in order]==[second]
            assert len(ui.api("dialogue")["rooms"])==1
            ui.shot("after-reload")
            ui.tap("恢复投递",held)
            expect(held).to_contain_text("已送达本机",timeout=35000)
            assert [text for text,_ in order]==[second,first] and len(set(key for _,key in order))==2
            ui.row.update(sent=len(order),pausedAfterReload=True,heldSentLast=True)
            ui.shot("settled")
        finally:
            ui.ctx.set_offline(False)
            ui.ctx.remove_listener("request",observe)
            other.close()
    rooms=ui.api("dialogue")["rooms"]
    assert len(rooms)==2 and all(r["revision"]==1 for r in rooms)
    assert sorted(ui.api("dialogue/"+r["id"])["turns"][0]["text"] for r in rooms)==sorted([first,second])
