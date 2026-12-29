from exercise import *
from direct import Direct
parser=argparse.ArgumentParser()
parser.add_argument("app",type=Path)
parser.add_argument("scenario")
parser.add_argument("mode",choices=["existing","new"])
parser.add_argument("name")
parser.add_argument("--revision",default=S["baseline"])
parser.add_argument("--sha256",default=S["sha256"])
args=parser.parse_args()
assert re.fullmatch("[a-z0-9-]+",args.name)
os.umask(0o077)
app=args.app.resolve()
assert re.fullmatch("[a-f0-9]{40}",args.revision)
output=HERE/args.revision[:8]/(args.name+".json")
assert not output.exists()
row={"scenario":args.scenario,"mode":args.mode,"width":1280 if args.mode=="existing" else 390,
     "revision":args.revision,"sha256":args.sha256,"criteria":H,
     "program":{path.name:sha(path.read_bytes()) for path in [Path(__file__),HERE/"exercise.py",HERE/"direct.py"]}}
row["report"]=args.name
run=None
try:
    row["manifest"]=validate(app,args.revision,args.sha256)
    with TemporaryDirectory(prefix="zm15-") as tmp:
        os.environ.update(HOME=tmp,TMPDIR=tmp)
        home=Path(tmp)
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path="/usr/bin/chromium",env=dict(PATH=os.defpath,LANG="C.UTF-8",HOME=tmp,TMPDIR=tmp),args=["--disable-background-networking","--disable-component-update","--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
            row["browser"]=browser.version
            try:
                run=Direct(app,home,browser,row)
                if args.scenario=="probe":
                    with run.session() as p:
                        run.setup()
                        run.click("工程项目",button(p.locator(".discussion"),"工程项目"))
                        run.click("新建工程")
                        expect(p.get_by_label("项目名称",exact=True)).to_be_visible(timeout=4000)
                        row["firstForm"]=safe(p.get_by_role("dialog").last.inner_text())
                else:
                    getattr(run,args.scenario)()
                assert not run.err
            finally:
                browser.close()
    row["passed"]=True
except Exception as exc:
    row["passed"]=False
    row["error"]=type(exc).__name__
    row["lines"]=[[Path(rec.filename).name,rec.lineno,rec.name] for rec in traceback.extract_tb(exc.__traceback__) if Path(rec.filename).resolve().is_relative_to(HERE)]
    if run: row["blocked"]=run.err
finally:
    if run: run.count()
    with output.open("x",encoding="utf-8") as out:
        out.write(safe(json.dumps(row,ensure_ascii=False,indent=2))+"\n")
    print(args.name,row['passed'],row.get("error"),row.get("lines"),row.get("attempted"),row.get("counts",{}).get("dispatch"),flush=True)
    if "lastScreen" in row:print(row["lastScreen"][:1300],flush=True)
    if not row["passed"]:sys.exit(1)
