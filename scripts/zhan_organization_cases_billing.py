"""A real browser with isolated, intentionally invented Chinese export and bank fixtures."""
import csv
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
2026-09-10 11:13:07,退款,NEVER-SHOP,NEVER-ACCOUNT,示例,不计收支,1.70,余额,退款成功,NEVER-REF-3,3,,
"""
    if wrong:
        data=data.replace("NEVER-SHOP","NEVER-OTHER")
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
        assert doc["data"]["portions"]==[[6,3,"20"],[6,5,"-1.7"]]
        assert owner.input_value().encode() not in saved.read_bytes() and b"NEVER-" not in saved.read_bytes()
        ui.row["savedMatch"]=True
    else:
        _choose(ui,area,"读入原核对单",saved)
        expect(area).to_contain_text("将恢复 1 组归属、2 条流水分配")
        expect(owner).to_have_value("")
        ui.tap("恢复本页归属",area)
        expect(area).to_contain_text("已关联 CNY 18.3 · 金额相符")
        expect(owner).to_be_disabled()
        ui.row["restoredMatch"]=True
    report=_download(ui,area,"导出明细 CSV（含姓名与金额）")
    assert b"NEVER-" not in report
    rows=list(csv.reader(report.decode("utf-8-sig").splitlines()))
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
    folder=ui.home/("synthetic-"+ui.row["phase"])
    folder.mkdir(mode=0o700)
    path=_openai(ui.app,folder)
    panel,leaks=_open(ui)
    _choose(ui,panel,"选择 FOCUS 账单",path)
    expect(panel).to_contain_text("6 行 · 4 组")
    expect(panel).to_contain_text("OpenAI 组织记录成本")
    expect(panel).to_contain_text("未匹配 6 行 · USD 12.5")
    select=panel.get_by_label("选择要核对的一组")
    area=panel.locator(".bill-settlement")
    area.locator("summary").click()
    _choose(ui,area,"选择扣款流水",_bank())
    expect(area).to_contain_text("银行 · 可核对 3 笔，排除 1 笔")
    panel.get_by_label("第 1 组归属").select_option(index=1)
    picker=area.get_by_label("同币种入账流水")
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
    expect(panel).to_contain_text("未匹配 2 行 · USD 0.75")
    report=_download(ui,area,"导出明细 CSV（含姓名与金额）")
    rows=list(csv.reader(report.decode("utf-8-sig").splitlines()))
    assert len(rows)==5 and rows[0][7]=="组织记录成本" and rows[1][7:10]==["4","4","0"]
    assert rows[2][7:10]==["7.75","7.75","0"] and rows[1][6]!=rows[2][6]
    assert all(r[-1]=="未关联" for r in rows[3:])
    assert not leaks and b"NEVER-" not in report and "proj_SAMPLE" not in panel.inner_text()
    ui.row.update(source="OpenAI Costs · 合成分页",groups=4,assigned=2,total="12.5",unassigned="0.75",
                  split=["4","7.75"],overlapRejected=True,bankEntries=3,reportDigest=sha256(report).hexdigest())
    area.get_by_role("region",name="按人核对流水").scroll_into_view_if_needed()
    ui.shot("split")
