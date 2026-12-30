"""FOCUS 1.0 CSV billing fields only. Synthetic rows, no account, vendor call or payment."""
import csv
import io

from playwright.sync_api import expect


def _sample(*, mixed=False, missing=False, other=False):
    fields=["BilledCost","BillingCurrency","BillingAccountId","ProviderName","InvoiceIssuerName",
            "BillingPeriodStart","BillingPeriodEnd","SubAccountId","ChargePeriodStart","ChargePeriodEnd",
            "ChargeClass","ChargeCategory","ListCost","EffectiveCost","ContractedCost","ChargeDescription","Tags"]
    if mixed:
        fields.append("EstimatedCostUsd")
    out=io.StringIO()
    writer=csv.writer(out)
    writer.writerow(fields)
    for i,(currency,account,amount,kind) in enumerate([
            ("USD","A","1.25000000001","Usage"),("USD","A","-0.25","Adjustment"),
            ("USD","B","0.40","Usage"),("CNY","A","19.30" if other else "18.30","Purchase"),("USD","A","8E-7","Usage"),
            ("USD",None,"0.10","Tax")]):
        first="2026-10-01T00:00:00Z" if i==4 else "2026-09-01 00:00:00"
        last="2026-11-01T00:00:00Z" if i==4 else "2026-10-01 00:00:00"
        values=["" if missing and i==1 else amount,currency,"NEVER-ACCOUNT","AWS","NEVER-ISSUER",
                first,last,"NEVER-SUB-"+account if account else "NULL",first,last,
                "Correction" if i==1 else "NULL",kind,"751.02","751.03","751.04",
                'NEVER-DETAIL, "line one"\ncontinued' if i==0 else "NEVER-NOTE",
                '{"name":"NEVER-TAG"}']
        writer.writerow(values+(["932.18"] if mixed else []))
    return dict(name="NEVER-FILENAME.csv",mimeType="text/csv",buffer=out.getvalue().encode("utf-8-sig"))


def bills(ui):
    p=ui.p
    ui.tap("菜单与对话")
    p.get_by_label("搜索工作台").fill("额度与费用")
    p.locator(".drawer-results").get_by_text("额度与费用",exact=True).click()
    area=p.get_by_role("region",name="旧版额度与费用")
    panel=area.get_by_role("region",name="核对云账单")
    expect(area).to_contain_text("尚未读入",timeout=30000)
    ui.tap("核对云账单",panel)
    expect(panel).to_contain_text("不能证明实际扣款")
    selected=panel.get_by_role("region",name="所选账单组")
    totals=panel.get_by_role("region",name="按账期与成员核对")
    expect(totals).to_have_count(0)
    assert not p.evaluate("Object.values(localStorage).some(v=>v.includes('NEVER-'))")
    leaks=[]
    activity=[]
    def guard(request):
        body=request.post_data_buffer or b""
        if ("NEVER-" in request.url or any(v in body for v in (b"NEVER-",b"1.25000000001",b"1.00000000001",b"BilledCost"))
                or request.url.endswith("/dialogue/funding")):
            leaks.append("unexpected bill request")
        if request.url.endswith("/dialogue/activity") and request.method=="POST":
            activity.append(request.post_data_json)
    p.on("request",guard)

    def choose(label="选择 FOCUS 账单",**values):
        with p.expect_file_chooser() as picker:
            ui.tap(label,panel)
        picker.value.set_files(_sample(**values))

    choose()
    expect(panel).to_contain_text("6 行 · 5 组 · 已手工归属 0 组")
    for text in ("未匹配 4 行 · USD 1.50000000001","未匹配 1 行 · USD 0.0000008","未匹配 1 行 · CNY 18.3"):
        expect(totals).to_contain_text(text)
    for text in ("NEVER-","751.02","751.03","751.04"):
        assert text not in panel.inner_text()
    totals.scroll_into_view_if_needed()
    ui.shot("unmatched")
    selected.locator("summary").click()
    expect(selected).to_contain_text("第 2 行 · 用量")
    expect(selected).to_contain_text("第 4 行 · 调整 · 前期更正")
    expect(selected).to_contain_text("USD -0.25")
    who=selected.get_by_role("combobox")
    labels=who.locator("option").all_text_contents()
    assert labels[0]=="未匹配" and len(labels)>2
    p.get_by_text("按原件行号定位",exact=True).click()
    line=panel.get_by_label("原件行号",exact=True)
    line.fill("3")  # Physical continuation of line 2.
    ui.tap("定位",panel)
    expect(panel).to_contain_text("当前组和归属未变")
    expect(who).to_be_disabled()
    line.fill("5")
    line.press("Enter")
    expect(selected).to_contain_text("第 2 组")
    expect(selected).to_contain_text("已定位到第 5 行")
    expect(who).to_have_value("")
    line.fill("4")
    ui.tap("定位",panel)
    expect(selected).to_contain_text("第 1 组")
    expect(selected).to_contain_text("已定位到第 4 行 · 调整 · 前期更正 · USD -0.25")
    expect(who).to_be_enabled()
    assert not activity
    compare=selected.get_by_role("region",name="对照本机用量")
    expect(compare).to_have_count(0)
    actor=p.get_by_label("筛选成员",exact=True)
    first,second=[who.locator("option").nth(i).get_attribute("value") for i in (1,2)]
    actor.select_option(first)
    expect(compare).to_contain_text(labels[1])
    expect(compare).to_contain_text("近七天 · 全部话题 · 没有分配给这位成员的回复")
    expect(compare).not_to_contain_text("词元")
    expect(compare).not_to_contain_text("USD")
    expect(who).to_have_value("")
    expect(totals).to_contain_text("未匹配 4 行 · USD 1.50000000001")
    compare.evaluate("el => el.scrollIntoView({block:'center',behavior:'instant'})")
    ui.shot("local-comparison")
    compare.get_by_role("button").click()
    expect(who).to_have_value(first)
    # Same subaccount, different period or currency must not become a batch target.
    expect(selected.get_by_role("button").filter(has_text="未匹配组也归给")).to_have_count(0)
    expect(totals).to_contain_text(labels[1]+" 2 行 · USD 1.00000000001")
    expect(totals).to_contain_text("未匹配 2 行 · USD 0.5")
    actor.select_option(second)
    expect(compare).to_contain_text(labels[2])
    expect(compare.get_by_role("button")).to_have_count(0)
    expect(who).to_have_value(first)
    actor.select_option("")
    expect(compare).to_have_count(0)
    expect(actor).to_be_enabled()
    expect(selected).to_contain_text("已定位到第 4 行")
    expect(who).to_have_value(first)
    assert [x.get("actor") for x in activity]==[first,second,None]
    assert all(set(x)<={"actor","start","end"} for x in activity)
    line.fill("")
    selected.locator("summary").click()
    selected.scroll_into_view_if_needed()
    ui.shot("group-correction")
    ui.tap("下一个未匹配组",panel)
    expect(selected).to_contain_text("第 2 组")
    who.select_option(index=2)
    expect(totals).to_contain_text(labels[2]+" 1 行 · USD 0.4")
    expect(totals).to_contain_text("未匹配 1 行 · USD 0.1")
    totals.scroll_into_view_if_needed()
    ui.shot("assigned")
    who.select_option(index=0)
    expect(totals).to_contain_text("未匹配 2 行 · USD 0.5")
    expect(totals).not_to_contain_text(labels[2]+" 1 行")
    groups=panel.get_by_label("选择要核对的一组")
    groups.select_option(value="4")
    expect(selected).to_contain_text("无子账户")
    choose("更换账单")
    expect(panel).to_contain_text("已选中同一份账单")
    expect(ui.btn("确认更换账单",panel)).to_have_count(0)
    expect(groups).to_have_value("4")
    expect(panel).to_contain_text("已手工归属 1 组")
    expect(totals).to_contain_text(labels[1]+" 2 行 · USD 1.00000000001")
    choose("更换账单",other=True)
    expect(ui.btn("确认更换账单",panel)).to_be_visible()
    # A later invalid selection must also invalidate the earlier pending confirmation.
    choose("更换账单",mixed=True)
    expect(panel).to_contain_text("账单包含估算")
    expect(ui.btn("确认更换账单",panel)).to_have_count(0)
    expect(totals).to_contain_text("未匹配 2 行 · USD 0.5")
    choose("更换账单",missing=True)
    expect(panel).to_contain_text("原件第 4 行")
    expect(panel).to_contain_text("本次未计入任何金额")
    expect(panel).to_contain_text("已保留原账单与核对结果")
    expect(groups).to_have_value("4")
    expect(totals).to_contain_text(labels[1]+" 2 行 · USD 1.00000000001")
    ui.shot("excluded")
    choose("更换账单",other=True)
    expect(panel).to_contain_text("更换将清除当前 1 组归属")
    expect(totals).to_contain_text("未匹配 1 行 · CNY 18.3")
    ui.tap("取消更换",panel)
    expect(groups).to_have_value("4")
    expect(panel).to_contain_text("已手工归属 1 组")
    choose("更换账单",other=True)
    ui.tap("确认更换账单",panel)
    expect(groups).to_have_value("0")
    expect(panel).to_contain_text("已手工归属 0 组")
    expect(totals).to_contain_text("未匹配 4 行 · USD 1.50000000001")
    expect(totals).to_contain_text("未匹配 1 行 · CNY 19.3")
    ui.row.update(sameFileRetained=True,failedImportRetained=True,cancelRetained=True,replaceConfirmed=True)
    ui.tap("核对云账单",panel)
    ui.tap("核对云账单",panel)
    expect(totals).to_have_count(0)
    choose()
    expect(totals).to_be_visible()
    ui.tap("移除本次账单",panel)
    expect(totals).to_have_count(0)
    choose()
    expect(totals).to_be_visible()
    assert not p.evaluate("""[localStorage,sessionStorage].some(s=>Object.values(s)
                             .some(v=>v.includes('NEVER-')||v.includes('1.50000000001')))""")
    p.remove_listener("request",guard)
    assert not leaks and len(activity)==3
    ui.tap("重新读取快照",area)
    expect(ui.btn("核对云账单",panel)).to_have_attribute("aria-expanded","false")
    expect(totals).to_have_count(0)
    assert "NEVER-" not in area.inner_text()
    ui.row.update(syntheticFocus=True,actualPaymentsVerified=False,billedRows=6,billedGroups=5,
                  currencies=["CNY","USD"],selectedMembers=2,upload=False,reset=True,
                  sourceLine=4,filteredAssignment=True,activityFilters=len(activity),automaticAssignments=0)
