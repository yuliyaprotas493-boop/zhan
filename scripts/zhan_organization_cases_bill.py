"""FOCUS 1.0 CSV billing fields only. Synthetic rows, no account, vendor call or payment."""
import csv
import io

from playwright.sync_api import expect


def _sample(*, mixed=False, missing=False):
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
            ("USD","B","0.40","Usage"),("CNY","A","18.30","Purchase"),("USD","A","8E-7","Usage"),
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
    def guard(request):
        if ("NEVER-" in request.url or b"NEVER-" in (request.post_data_buffer or b"")
                or request.url.endswith("/dialogue/funding")):
            leaks.append("unexpected bill request")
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
    who.select_option(index=1)
    expect(totals).to_contain_text(labels[1]+" 2 行 · USD 1.00000000001")
    expect(totals).to_contain_text("未匹配 2 行 · USD 0.5")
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
    panel.get_by_label("选择要核对的一组").select_option(value="4")
    expect(selected).to_contain_text("无子账户")
    choose("更换账单")
    expect(panel).to_contain_text("已手工归属 0 组")
    expect(totals).to_contain_text("未匹配 4 行 · USD 1.50000000001")
    choose("更换账单",mixed=True)
    expect(panel).to_contain_text("账单包含估算")
    expect(totals).to_have_count(0)
    choose(missing=True)
    expect(panel).to_contain_text("原件第 4 行")
    expect(panel).to_contain_text("本次未计入任何金额")
    expect(totals).to_have_count(0)
    ui.shot("excluded")
    choose()
    expect(totals).to_be_visible()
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
    assert not leaks
    ui.tap("重新读取快照",area)
    expect(ui.btn("核对云账单",panel)).to_have_attribute("aria-expanded","false")
    expect(totals).to_have_count(0)
    assert "NEVER-" not in area.inner_text()
    ui.row.update(syntheticFocus=True,actualPaymentsVerified=False,billedRows=6,billedGroups=5,
                  currencies=["CNY","USD"],selectedMembers=2,upload=False,reset=True)
