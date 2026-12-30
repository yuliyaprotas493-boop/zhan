"""A real browser with isolated, intentionally invented Chinese export and bank fixtures."""
import csv
from decimal import Decimal
from io import StringIO
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from playwright.sync_api import expect
from zhan_organization_cases_bill import _sample


def _open(ui):
    page=ui.p
    ui.tap("菜单与对话")
    page.get_by_label("搜索工作台").fill("额度与费用")
    page.locator(".drawer-results").get_by_text("额度与费用",exact=True).click()
    panel=page.get_by_role("region",name="核对云账单")
    ui.tap("核对云账单",panel)
    leaks=[]
    def watch(req):
        data=req.post_data_buffer or b""
        if any(x in data or x in req.url.encode() for x in (b"NEVER-",b"zhan-billing-map",b"1.25000000001",b"BkToCstmrStmt")):
            leaks.append(True)
    page.on("request",watch)
    return panel,leaks


def _choose(ui,panel,name,contents):
    with ui.p.expect_file_chooser() as picker:
        ui.tap(name,panel)
    picker.value.set_files(contents)


def _download(ui,panel,name):
    with ui.p.expect_download(timeout=20000) as download:
        ui.tap(name,panel)
    return download.value.path().read_bytes()


def _statement(wrong=False):
    data="""支付宝账户变动明细（格式测试）
交易时间,交易分类,交易对方,对方账号,商品说明,收/支,金额,收/付款方式,交易状态,交易订单号,商家订单号,备注,
2026-09-09 11:13:07,消费,NEVER-SHOP,NEVER-ACCOUNT,示例,支出,20.00,余额,交易成功,NEVER-REF-1,1,,
2026-09-09 11:13:07,消费,NEVER-SHOP,NEVER-ACCOUNT,示例,支出,999,余额,等待确认收货,NEVER-REF-2,2,,
2026-09-10 11:13:07,日用百货,NEVER-SHOP,NEVER-ACCOUNT,示例,不计收支,1.70,余额,退款成功,NEVER-REF-3,3,,
"""
    if wrong:
        data=data.replace("NEVER-SHOP","NEVER-OTHER").replace("NEVER-REF-3","NEVER-REF-4")
    return dict(name="NEVER-WALLET.csv",mimeType="text/csv",buffer=data.encode("gb18030"))


def payments(ui):
    panel,leaks=_open(ui)
    page=ui.p
    _choose(ui,panel,"选择 FOCUS 账单",_sample())
    expect(panel).to_contain_text("6 行 · 5 组")
    selector=panel.get_by_label("选择要核对的一组")
    selector.select_option("2")
    area=panel.locator(".bill-settlement")
    owner=panel.get_by_label("第 3 组归属")
    saved=ui.home/"private-match.json"
    if ui.fresh:
        owner.select_option(index=1)
    area.locator("summary").click()
    if not ui.fresh:
        _choose(ui,panel,"选择扣款流水",_statement(True))
        expect(area).to_contain_text("可核对 2 笔")
        _choose(ui,panel,"读入原核对单",saved)
        expect(area).to_contain_text("入账流水原件不同")
        expect(owner).to_have_value("")
        ui.tap("移除流水及其分配",area)
        ui.row["wrongStatementRefused"]=True
    _choose(ui,panel,"选择扣款流水",_statement())
    expect(area).to_contain_text("支付宝 · 可核对 2 笔，排除 1 笔")
    if ui.fresh:
        entries=area.get_by_label("同币种入账流水")
        entries.select_option("3")
        ui.tap("关联到第 3 组",area)
        expect(area).to_contain_text("差额 CNY -1.7")
        expect(owner).to_be_disabled()
        entries.select_option("5")
        ui.tap("关联到第 3 组",area)
        expect(area).to_contain_text("已关联 CNY 18.3 · 金额相符")
        expect(area).to_contain_text("关联净支出 CNY 18.3 · 差额 CNY 0")
        saved.write_bytes(_download(ui,area,"下载核对单"))
        doc=json.loads(saved.read_bytes())
        assert doc["data"]["schema"]=="zhan-billing-map/v2" and len(doc["data"]["scope"])==64
        assert doc["data"]["statements"]==[sha256(_statement()["buffer"]).hexdigest()]
        assert doc["data"]["portions"]==[[6,0,3,"20"],[6,0,5,"-1.7"]]
        assert owner.input_value().encode() not in saved.read_bytes() and b"NEVER-" not in saved.read_bytes()
        ui.row["savedMatch"]=True
    else:
        _choose(ui,area,"读入原核对单",saved)
        expect(area).to_contain_text("将恢复 1 组归属、2 条流水分配")
        preview=area.get_by_role("region",name="按人预览恢复结果")
        expect(preview).to_contain_text(owner.locator("option").nth(1).inner_text())
        expect(preview).to_contain_text("关联净支出 CNY 18.3 · 差额 CNY 0")
        expect(owner).to_have_value("")
        ui.tap("恢复本页归属",area)
        expect(area).to_contain_text("已关联 CNY 18.3 · 金额相符")
        expect(owner).to_be_disabled()
        ui.row["restoredMatch"]=True
    _choose(ui,panel,"更换账单",_sample(missing=True))
    expect(panel).to_contain_text("已保留原账单与核对结果")
    expect(area).to_contain_text("已关联 CNY 18.3 · 金额相符")
    _choose(ui,panel,"更换账单",_sample(other=True))
    expect(panel).to_contain_text("1 组归属、1 份流水和 2 条分配")
    ui.tap("取消更换",panel)
    expect(selector).to_have_value("2")
    expect(owner).to_be_disabled()
    assert saved.read_bytes()==_download(ui,area,"下载核对单")
    ui.row.update(replacementPreservedAllocations=True)
    report=_download(ui,area,"导出明细 CSV（含姓名与金额）")
    assert b"NEVER-" not in report
    rows=list(csv.reader(report.decode("utf-8-sig").splitlines()))
    assert rows[0][4]=="账期 UTC" and "未关联按零计" in rows[0][9]
    assert len(rows)==6 and rows[3][5]=="CNY" and rows[3][7:10]==["18.3","18.3","0"]
    assert rows[3][-1]=="金额相符" and sum(r[-1]=="未关联" for r in rows)==4
    ui.row.update(mapDigest=sha256(saved.read_bytes()).hexdigest(),reportDigest=sha256(report).hexdigest(),
                  currency="CNY",booked="18.30",excluded=1,refund="1.70",balancedGroups=1)
    area.get_by_role("region",name="按人核对流水").scroll_into_view_if_needed()
    ui.shot("reconciled")
    ui.tap("解除第 3 行的关联",area)
    expect(area).to_contain_text("差额 CNY 20")
    ui.tap("解除第 5 行的关联",area)
    expect(owner).to_be_enabled()
    owner.select_option("")
    expect(area).not_to_contain_text("已关联 CNY")
    assert not leaks and "NEVER-" not in panel.inner_text()
    assert not page.evaluate("Object.values(localStorage).some(v=>/NEVER-|zhan-billing-map/.test(v))")
    ui.tap("移除本次账单",panel)
    expect(area).to_have_count(0)
    _mixed_payments(ui,panel)
    assert not leaks and "NEVER-" not in panel.inner_text()
    assert not page.evaluate("""[localStorage,sessionStorage].some(store=>
        Object.values(store).some(v=>/NEVER-|zhan-billing-map/.test(v)))""")


def _wechat():
    data="""微信支付交易明细（格式测试）
交易时间,交易类型,交易对方,商品,收/支,金额(元),支付方式,当前状态,交易单号,商户单号,备注
2026-09-11 11:13:07,消费,NEVER-SHOP,示例,支出,¥5.70,零钱,支付成功,NEVER-REF-1,m,
2026-09-12 11:13:07,消费,NEVER-SHOP,示例,支出,¥19,零钱,未知状态,NEVER-REF-2,m,
"""
    return dict(name="NEVER-WECHAT.csv",mimeType="text/csv",buffer=data.encode("utf-8-sig"))


def _mixed_payments(ui,panel):
    # A second CNY group on the same subaccount, billed by a different issuer.
    bill=_sample()
    rows=list(csv.reader(StringIO(bill["buffer"].decode("utf-8-sig"))))
    extra=rows[4].copy()
    assert extra[0]=="18.30"
    extra[0],extra[4]="5.70","NEVER-SECOND-ISSUER"
    output=StringIO(newline="")
    csv.writer(output).writerows([*rows,extra])
    bill["buffer"]=output.getvalue().encode("utf-8-sig")
    _choose(ui,panel,"选择 FOCUS 账单",bill)
    expect(panel).to_contain_text("7 行 · 6 组")
    choose=panel.get_by_label("选择要核对的一组")
    choose.select_option("2")
    area=panel.locator(".bill-settlement")
    area.locator("summary").click()
    saved=ui.home/"private-mixed.json"
    owner=panel.get_by_label("第 3 组归属")
    switch=area.get_by_label("切换入账原件")
    entries=area.get_by_label("同币种入账流水")
    wx_digest=sha256(_wechat()["buffer"]).hexdigest()
    if ui.fresh:
        _choose(ui,area,"选择扣款流水",[_wechat(),_statement()])
        expect(area).to_contain_text("支付宝 · 可核对 2 笔，排除 1 笔")
        owner.select_option(index=1)
        assert not panel.get_by_role("button").filter(has_text="未匹配组也归给").count()
        for position in ("3","5"):
            entries.select_option(position)
            ui.tap("关联到第 3 组",area)
        expect(area).to_contain_text("已关联 CNY 18.3 · 金额相符")
        _choose(ui,area,"添加扣款流水",_statement())
        expect(area).to_contain_text("已选择相同的入账原件")
        _choose(ui,area,"添加扣款流水",_statement(True))
        expect(area).to_contain_text("支付宝原件中有重复交易号")
        expect(area).to_contain_text("已关联 CNY 18.3 · 金额相符")
        choose.select_option("5")
        panel.get_by_label("第 6 组归属").select_option(index=1)
        switch.select_option(wx_digest)
        expect(area).to_contain_text("微信支付 · 可核对 1 笔，排除 1 笔")
        entries.select_option("3")
        part=area.get_by_label("本组分配金额")
        part.fill("0.005")
        _choose(ui,panel,"更换账单",_sample())
        expect(panel).to_contain_text("2 组归属、2 份流水和 2 条分配")
        ui.tap("取消更换",panel)
        expect(choose).to_have_value("5")
        expect(switch).to_have_value(wx_digest)
        expect(entries).to_have_value("3")
        expect(part).to_have_value("0.005")
        ui.tap("关联到第 6 组",area)
        expect(area).to_contain_text("精确到分")
        part.fill("")
        ui.tap("关联到第 6 组",area)
        expect(area).to_contain_text("已关联 CNY 5.7 · 金额相符")
        saved.write_bytes(_download(ui,area,"下载核对单"))
        data=json.loads(saved.read_bytes())["data"]
        assert len(data["statements"])==2 and len(data["portions"])==3
        assert b"NEVER-" not in saved.read_bytes()
        ui.row.update(mixedSaved=True,duplicateRefused=True,partialOverlapRefused=True,subCentRefused=True)
    else:
        _choose(ui,area,"选择扣款流水",_statement())
        expect(area).to_contain_text("支付宝 · 可核对 2 笔")
        _choose(ui,area,"读入原核对单",saved)
        expect(area).to_contain_text("入账流水原件不同")
        _choose(ui,area,"添加扣款流水",_wechat())
        expect(area).to_contain_text("微信支付 · 可核对 1 笔，排除 1 笔")
        _choose(ui,area,"读入原核对单",saved)
        expect(area).to_contain_text("将恢复 2 组归属、3 条流水分配")
        preview=area.get_by_role("region",name="按人预览恢复结果")
        expect(preview).to_contain_text("计费 CNY 24")
        expect(preview).to_contain_text("关联净支出 CNY 24 · 差额 CNY 0")
        expect(owner).to_have_value("")
        preview.scroll_into_view_if_needed()
        ui.shot("mixed-preview")
        ui.tap("恢复本页归属",area)
        expect(owner).to_be_disabled()
        assert saved.read_bytes()==_download(ui,area,"下载核对单")
        ui.row.update(mixedRestored=True,missingStatementRefused=True)
    expect(area).to_contain_text("跨渠道无法自动去重")
    expect(area).to_contain_text("关联净支出 CNY 24 · 差额 CNY 0")
    expect(switch).to_have_value(wx_digest)
    report=_download(ui,area,"导出明细 CSV（含姓名与金额）")
    rows=list(csv.reader(report.decode("utf-8-sig").splitlines()))
    assert "支付宝" in rows[3][10] and "微信支付" in rows[6][10] and b"NEVER-" not in report
    ui.tap("移除这份流水及其分配",area)
    totals=area.get_by_role("region",name="按人核对流水")
    expect(totals).to_contain_text("关联净支出 CNY 18.3 · 差额 CNY 5.7")
    expect(totals).to_contain_text("2 组中 1 组待核")
    partial=_download(ui,area,"导出明细 CSV（含姓名与金额）")
    rows=list(csv.reader(partial.decode("utf-8-sig").splitlines()))
    assert rows[3][6]==rows[6][6] and rows[6][7:10]==["5.7","0","5.7"] and rows[6][-1]=="未关联"
    assert sum(Decimal(r[9]) for r in rows if r[5]=="CNY" and r[6]==rows[3][6])==Decimal("5.70")
    totals.scroll_into_view_if_needed()
    ui.shot("partial")
    ui.row.update(mixedReportDigest=sha256(report).hexdigest(),partialDifference="5.70",mixedEntries=3)

    # Same original date, direction, currency and amount. Both groups still
    # balance numerically after splitting, but neither is confirmed.
    other=_wechat()
    other["buffer"]=other["buffer"].replace(b"09-11",b"09-09").replace(b"5.70",b"20.00")
    choose.select_option("5")
    _choose(ui,area,"添加扣款流水",other)
    expect(area).to_contain_text("微信支付 · 可核对 1 笔")
    entries.select_option("3")
    expect(area).to_contain_text("其他渠道已关联同日")
    area.get_by_label("本组分配金额").fill("5.70")
    ui.tap("关联到第 6 组",area)
    expect(area).to_contain_text("疑似跨渠道重复，待核 · 差额 CNY 0")
    expect(totals).to_contain_text("2 组中 2 组待核")
    flagged=_download(ui,area,"导出明细 CSV（含姓名与金额）")
    rows=list(csv.reader(flagged.decode("utf-8-sig").splitlines()))
    assert rows[3][-1]==rows[6][-1]=="疑似跨渠道重复，待核"
    assert rows[3][9]==rows[6][9]=="0"
    totals.scroll_into_view_if_needed()
    ui.shot("possible-repeat")
    ui.row.update(suspectedGroups=2)


def _openai(app,folder):
    args=[sys.executable,"-IB",str(Path(app).with_name("tools")/"zhan_cost_receipt.py"),
          "--start","2026-12-01","--end","2026-12-03","--organization","org-SAMPLE","--output",str(folder/"out"),
          "--input"]
    for index,values in enumerate(((4.125,7.75,0.25),(-0.125,0,0.50))):
        start=1796083200+index*86400
        rows=[dict(object="organization.costs.result",amount=dict(value=value,currency="usd"),project_id=project,
                   api_key_id=None,line_item=None) for value,project in zip(values,("proj_SAMPLEA","proj_SAMPLEB",None))]
        bucket=dict(object="bucket",start_time=start,end_time=start+86400,results=rows)
        data=dict(object="page",data=[bucket],has_more=index==0,next_page="synthetic_page_2" if not index else None)
        path=folder/("page"+str(index+1)+".json")
        path.write_text(json.dumps(data))
        args.append(str(path))
    subprocess.run(args,cwd=folder,capture_output=True,check=True,timeout=15)
    return folder/"out"/"charges.csv"


def _anthropic(app,folder,*,analytics=False):
    args=[sys.executable,"-IB",str(Path(app).with_name("tools")/"zhan_cost_receipt.py"),
          "--provider","anthropic-analytics" if analytics else "anthropic","--organization","12345678-1234-5678-1234-567812345678",
          "--start","2026-12-01","--end","2026-12-03","--output",str(folder/"out"),"--input"]
    for i,values in enumerate((("123.78912","725.0","50"),("276.21088","50","25"))):
        rows=[dict(amount=value,currency="USD",workspace_id=workspace,description=None,model=None)
              for value,workspace in zip(values,("wrkspc_PRIVATEA","wrkspc_PRIVATEB",None))]
        day=dict(starting_at=f"2026-12-0{i+1}T00:00:00Z",ending_at=f"2026-12-0{i+2}T00:00:00Z",results=rows)
        path=folder/("page"+str(i+1)+".json")
        page=dict(data=[day],has_more=i==0,next_page="isolated" if not i else None)
        if analytics:
            actors=[dict(type="user_actor",user_id="user_PRIVATEAA1",deleted=False,
                         name="NEVER-PRIVATE",email_address="client@example.invalid"),
                    dict(type="service_account_actor",service_account_id="svac_PRIVATEBB1"),None]
            # time ascending, amount descending within a day
            if i==0:
                values=("123.789120","50.000000","50.000000")
            else:
                values=("725.000000","276.210880","25.000000")
                actors[0],actors[1]=actors[1],actors[0]
            page.update(data_refreshed_at="2026-12-04T01:45:00Z",
                        data=[dict(group=dict(actor=actor),starting_at=day["starting_at"],ending_at=day["ending_at"],
                                   cost=dict(amount=value,currency="USD",list_amount="950.000000",requests=4))
                              for actor,value in zip(actors,values)])
        path.write_text(json.dumps(page))
        args.append(str(path))
    subprocess.run(args,cwd=folder,capture_output=True,check=True,timeout=15)
    path=folder/"out"/"charges.csv"
    rows=list(csv.DictReader(path.read_text().splitlines()))
    later=4 if analytics else 3
    assert rows[0]["BilledCost"]=="1.2378912" and rows[later]["BilledCost"]=="2.7621088"
    assert rows[0]["SubAccountId"]==rows[later]["SubAccountId"]!=rows[1]["SubAccountId"]
    assert all("PRIVATE" not in file.read_text() and "example.invalid" not in file.read_text()
               for file in (path,path.with_name("receipt.json")))
    if analytics:
        assert [r["x_ZhanActorType"] for r in rows]==["user_actor","service_account_actor","unknown",
                                                        "service_account_actor","user_actor","unknown"]
        assert all(r["x_ZhanBucket"]=="1" for r in rows)
    return path


def _bank():
    doc="""<?xml version="1.0" encoding="utf-8"?>
<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.08">
<BkToCstmrStmt><Stmt><Id>NEVER-ACCOUNT</Id>"""
    for index,(code,currency,value,status) in enumerate((
            ("DBIT","USD","11.75","BOOK"),("DBIT","USD","1234","PDNG"),
            ("DBIT","CNY","1","BOOK"),("CRDT","USD","0.25","BOOK"))):
        doc+=f"""<Ntry><NtryRef>NEVER-REF-{index}</NtryRef><Amt Ccy="{currency}">{value}</Amt>
        <CdtDbtInd>{code}</CdtDbtInd><Sts><Cd>{status}</Cd></Sts>
        <BookgDt><Dt>2026-12-08</Dt></BookgDt></Ntry>"""
    return dict(name="NEVER-BANK.xml",mimeType="application/xml",buffer=(doc+"</Stmt></BkToCstmrStmt></Document>").encode())


def costsplit(ui):
    _split(ui,"OpenAI",_openai)


def anthropic(ui):
    _split(ui,"Anthropic",_anthropic)


def analytics(ui):
    _split(ui,"Anthropic",lambda app,folder:_anthropic(app,folder,analytics=True),by_actor=True)


def _split(ui,provider,convert,*,by_actor=False):
    folder=ui.home/"synthetic-fresh"
    saved=ui.home/"private-split.json"
    if ui.fresh:
        folder.mkdir(mode=0o700)
        path=convert(ui.app,folder)
    else:
        # Reopen the original generated CSV and downloaded map across process restarts.
        path=folder/"out"/"charges.csv"
        assert path.is_file() and saved.is_file()
    panel,leaks=_open(ui)
    _choose(ui,panel,"选择 FOCUS 账单",path)
    expect(panel).to_contain_text("6 行 · 4 组")
    expect(panel).to_contain_text(provider+" 组织记录成本")
    receipt=path.with_name("receipt.json")
    compare="比对同批次的 receipt.json"
    actual=json.loads(receipt.read_bytes())
    assert len(actual["lines"])==6 and len(actual["pages"])==2
    expect(panel).to_contain_text("尚未比对核对文件")
    text="CSV 摘要、区间、行号和金额与核对文件一致，共 2 页、6 行。"
    _choose(ui,panel,compare,receipt)
    expect(panel).to_contain_text(text)
    # The old success indicator must disappear on a mismatched check.
    bad=dict(actual,csvSha256="a"*64)
    _choose(ui,panel,compare,dict(name="receipt.json",mimeType="application/json",
                                    buffer=(json.dumps(bad,ensure_ascii=False,indent=2)+"\n").encode()))
    expect(panel).to_contain_text("核对文件与当前明细不符")
    expect(panel).not_to_contain_text(text)
    _choose(ui,panel,compare,receipt)
    expect(panel).to_contain_text(text)
    ui.row["receiptCheck"]=dict(pages=2,rows=6,staleCleared=True)
    ui.btn(compare,panel).evaluate("e=>e.scrollIntoView({block:'center',behavior:'instant'})")
    ui.shot("receipt-check")
    if by_actor:
        expect(panel).to_contain_text("按用量归属核对")
        expect(panel).to_contain_text("未列出的日期不推断为零")
        select=panel.get_by_label("选择要核对的一组")
        assert all(word in select.inner_text() for word in ("平台用户","服务账号","归属未明"))
        assert "PRIVATE" not in panel.inner_text() and "example.invalid" not in panel.inner_text()
        ui.shot("actor")
    elif provider=="Anthropic":
        expect(panel).to_contain_text("按工作区核对")
        expect(panel).to_contain_text("可能缺少优先服务费用")
        assert "wrkspc_" not in panel.inner_text()
        ui.shot("workspace")
    expect(panel).to_contain_text("未匹配 6 行 · USD 12.5")
    select=panel.get_by_label("选择要核对的一组")
    area=panel.locator(".bill-settlement")
    area.locator("summary").click()
    owner1=panel.get_by_label("第 1 组归属")
    picker=area.get_by_label("同币种入账流水")
    if ui.fresh:
        _choose(ui,area,"选择扣款流水",_bank())
        expect(area).to_contain_text("银行 · 可核对 3 笔，排除 1 笔")
        owner1.select_option(index=1)
        assert picker.locator("option").count()==3 and "CNY" not in picker.inner_text()
        picker.select_option("1")
        area.get_by_label("本组分配金额").fill("4")
        ui.tap("关联到第 1 组",area)
        expect(area).to_contain_text("已关联 USD 4 · 金额相符")
        select.select_option("1")
        panel.get_by_label("第 2 组归属").select_option(index=2)
        picker.select_option("1")
        expect(area).to_contain_text("剩余可分配 USD 7.75")
        portion=area.get_by_label("本组分配金额")
        portion.fill("8")
        ui.tap("关联到第 2 组",area)
        expect(area).to_contain_text("剩余金额不足")
        portion.fill("")
        ui.tap("关联到第 2 组",area)
        expect(area).to_contain_text("已关联 USD 7.75 · 金额相符")
        # Even an unallocated original is part of the saved record.
        _choose(ui,area,"添加扣款流水",_statement())
        expect(area).to_contain_text("没有 USD 流水，不能跨币种抵扣")
        expect(picker).to_have_count(0)
        area.get_by_label("切换入账原件").select_option(sha256(_bank()["buffer"]).hexdigest())
        saved.write_bytes(_download(ui,area,"下载核对单"))
        data=json.loads(saved.read_bytes())["data"]
        assert len(data["statements"])==2 and [r[3] for r in data["portions"]]==["4","7.75"]
        assert b"NEVER-" not in saved.read_bytes()
        ui.row.update(savedMatch=True,overlapRejected=True,wrongCurrencyExcluded=True)
    else:
        _choose(ui,area,"选择扣款流水",[_statement(),_bank()])
        expect(area).to_contain_text("银行 · 可核对 3 笔，排除 1 笔")
        _choose(ui,area,"读入原核对单",saved)
        expect(area).to_contain_text("将恢复 2 组归属、2 条流水分配")
        preview=area.get_by_role("region",name="按人预览恢复结果")
        expect(preview).to_contain_text("关联净支出 USD 4 · 差额 USD 0")
        expect(preview).to_contain_text("关联净支出 USD 7.75 · 差额 USD 0")
        expect(owner1).to_have_value("")
        preview.scroll_into_view_if_needed()
        ui.shot("split-preview")
        ui.tap("恢复本页归属",area)
        expect(owner1).to_be_disabled()
        expect(area).to_contain_text("已关联 USD 4 · 金额相符")
        select.select_option("1")
        expect(panel.get_by_label("第 2 组归属")).to_be_disabled()
        expect(area).to_contain_text("已关联 USD 7.75 · 金额相符")
        assert saved.read_bytes()==_download(ui,area,"下载核对单")
        ui.row.update(restoredMatch=True)
    expect(area).to_contain_text("跨渠道无法自动去重")
    # The disabled option is inside an enabled select. Check the DOM flag
    # and confirm the actual keyboard skips the already fully allocated row.
    expect(picker.locator('option[value="1"]')).to_have_js_property("disabled",True)
    assert picker.locator("option").count()==3 and "CNY" not in picker.inner_text()
    picker.press("ArrowDown")
    expect(picker).to_have_value("4")
    expect(area).to_contain_text("剩余可分配 USD -0.25")
    picker.press("ArrowUp")
    expect(picker).to_have_value("0")
    expect(panel).to_contain_text("未匹配 2 行 · USD 0.75")
    report=_download(ui,area,"导出明细 CSV（含姓名与金额）")
    rows=list(csv.reader(report.decode("utf-8-sig").splitlines()))
    assert rows[0][4]=="查询区间 UTC" and rows[1][4]=="2026-12-01 至 2026-12-03"
    assert len(rows)==5 and rows[0][7]=="组织记录成本" and rows[1][7:10]==["4","4","0"]
    assert rows[2][7:10]==["7.75","7.75","0"] and rows[1][6]!=rows[2][6]
    assert all(r[-1]=="未关联" for r in rows[3:])
    assert not leaks and b"NEVER-" not in report and "proj_SAMPLE" not in panel.inner_text()
    ui.row.update(source=provider+(" Analytics" if by_actor else "")+" Costs · 合成分页",groups=4,assigned=2,total="12.5",unassigned="0.75",
                  split=["4","7.75"],bankEntries=3,reportDigest=sha256(report).hexdigest(),
                  mapDigest=sha256(saved.read_bytes()).hexdigest())
    area.get_by_role("region",name="按人核对流水").scroll_into_view_if_needed()
    ui.shot("split")
