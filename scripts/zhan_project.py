#!/usr/bin/env -S python3 -IB
"""绽 · 本机个人空间与源码维护。可以先记录想法，委托工程前再单独授权。"""
import os
import sys

if __name__ == "__main__" and not sys.flags.isolated:
    os.execv(sys.executable,[sys.executable,"-IB",__file__,*sys.argv[1:]])

import argparse
from hashlib import sha256
import json
from pathlib import Path
import platform
import re
import sqlite3

HERE = Path(__file__).resolve()
PACKAGED = HERE.name == "start.py"
ROOT = HERE.parent if PACKAGED else HERE.parents[1]


def require(condition,message):
    if not condition:
        raise ValueError(message)


def boot():
    sys.dont_write_bytecode = True
    require(sys.platform=="linux" and platform.machine()=="x86_64" and sys.version_info >= (3,11),
            "需要 Linux x86_64 和 Python 3.11 或更新版本。")
    import cryptography
    raw = None
    if PACKAGED:
        libc, version = platform.libc_ver()
        require(libc=="glibc" and tuple(map(int,version.split(".")[:2])) >= (2,39),
                "当前 Linux 包需要 glibc 2.39 或更新版本。")
        manifest = ROOT/"manifest.json"
        require(manifest.is_file() and not manifest.is_symlink(),"请选择完整的项目包。")
        raw = manifest.read_bytes()
        obj = json.loads(raw)
        expected = obj["sha256"]
        found = {p for p in ROOT.rglob("*") if p.is_symlink() or not p.is_dir()}
        require(found=={ROOT/p for p in (*expected,"manifest.json")}
                and all(p.is_file() and not p.is_symlink() and p.stat().st_nlink==1 for p in found),
                "包内文件已变化。请解压到新的空目录。")
        for name,digest in expected.items():
            path=ROOT/name
            require(path.is_relative_to(ROOT) and path.resolve()==path and sha256(path.read_bytes()).hexdigest()==digest,
                    "安装包校验失败。请核对下载摘要并重新解压。")
        for name in obj["binaries"]:
            require(name in expected,"运行内核未列入安装清单。")
            if not os.access(ROOT/name,os.X_OK):
                (ROOT/name).chmod(0o700)
    for name in list(os.environ):
        if name.startswith(("STAGE_","CONSOLE_","GENAI_","ZHAN_")):
            del os.environ[name]
    os.environ.update(ORG_RUST_CHECK="1",CONSOLE_DATA_DIR="/dev/null",STAGE_E_MODEL_ALLOW_PAID="0",
        STAGE_E_MODEL_ROUTE_FILE="",CONSOLE_CORE_BIN=str(ROOT/"backend/core-rust/target/release/console-core"))
    sys.path.insert(0,str(ROOT/"backend"))
    from stage_e.continuity.trial import ProjectSeal
    if raw is not None:
        return ProjectSeal(ROOT,raw)
    from stage_e.project_server import _development_issue
    require((ROOT/".git").exists() and not _development_issue(),"请从原始可核验的开发分支运行，或使用完整项目包。")
    return None


def path(s):
    value=Path(s).expanduser().absolute()
    if value.resolve()!=value:
        raise argparse.ArgumentTypeError("请使用直接路径，不能含链接和上级跳转。")
    return value


def arguments():
    cli=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    subs=cli.add_subparsers(dest="action",required=True)
    def add(name,description,*fields):
        cmd=subs.add_parser(name,help=description,description=description,allow_abbrev=False)
        for field in fields:
            cmd.add_argument("--"+field,required=True,type=str if field in ("goal","trial","order") else path)
        return cmd
    add("check","校验应用和运行条件")
    add("verify","用独立取得的独审员公开身份，核对从 V9 下载的整份核对包","packet","reviewer")
    add("trial","离线核对签名、原件和交付，生成新的试用源码目录","packet","reviewer","source","destination")
    p=add("identity","为本人创建一个独立身份，仅交出 public.json","home")
    p.add_argument("--role",required=True,choices=("engineer","reviewer"))
    p.add_argument("--member",required=True,help="长期成员标识")
    p.add_argument("--family",required=True,help="实际作者或审核来源，不得靠改名伪装独立审核")
    p=add("start","直接打开个人空间。工程项目需另备目录、源码、双方公开身份和额度。")
    p.add_argument("--data",type=path,help="私人数据目录。省略时只会打开默认个人空间。")
    p.add_argument("--from-personal",type=path,help="本次工程可由本人选取想法的既有个人空间目录")
    p.add_argument("--feishu-state",type=Path,help="个人空间管理本人已有私有飞书登记目录。只读、限时登记或撤销，不联网")
    p.add_argument("--issue-policy",type=Path,help="个人空间查看本人已授权的本机工单收件库，指定私有策略文件绝对路径")
    p.add_argument("--quota-provider",action="append",
                   choices=("minimax","minimax-io","glm","glm-cn","opencode-go","qoder","qoder-cn","kimi"),
                   help="仅个人空间。允许在额度页手动查询此平台的订阅余量，可多次指定")
    p.add_argument("--local-approvals",action="store_true",help="在个人空间接收本机插件权限申请，只可拒绝本次或回原客户端核对")
    p.add_argument("--legacy-source",type=path,help="仅供个人空间只读查看的旧工作台快照目录。默认不接入")
    p.add_argument("--orca-replay-sha256",help="锁定旧事件导出的 orca-replay.json 摘要，配合 --legacy-source 查看和续读")
    p.add_argument("--orca-evidence-sha256",help="锁定旧目标导出的 orca-evidence.json 文件摘要，配合 --legacy-source 只读查验")
    for name in ("source","engineer","reviewer"):
        p.add_argument("--"+name,type=path)
    p.add_argument("--orders",type=int,help="首批可提工单总数，默认 1，最多 64")
    p.add_argument("--crew-local",type=path,nargs=3,metavar=("OPENCODE","CODEX","LLAMA_TGZ"),
                   help="个人空间本机群答工具，须同时选两套本机引擎并限定次数")
    p.add_argument("--crew-calls",type=int,help="本空间累计允许的本机群答调用总次数，每次提问最多两路")
    p.add_argument("--chat-engine", type=path, help="预选已核验的本机模型目录。省略次数时在 V9 各空间分别连接")
    p.add_argument("--chat-alternate",type=path,help="个人空间第二套已核验本机模型。需配合 --chat-engine，在 V9 明确启用后才可使用")
    p.add_argument("--chat-calls", type=int, help="本空间累计本机回复次数上限，含在途与结果待核的次数。重启不重置")
    p.add_argument("--port",type=int,default=0,help="仅监听 127.0.0.1，默认自动选端口")
    opening=p.add_mutually_exclusive_group()
    opening.add_argument("--browser",action="store_true",help="打开浏览器并进行一次本机连接")
    opening.add_argument("--link",action="store_true",help="在私有终端显示一次性连接")
    add("orders","列出本机已登记的工单编号和待办动作","data")
    actor=("data","goal","home")
    p=add("confirm-links","独审核对同一已签收版本的共同改动。默认只预览，不会签署。",*actor)
    p.add_argument("--request",required=True,help="orders 显示的复核请求编号")
    decision=p.add_mutually_exclusive_group()
    decision.add_argument("--confirm",action="store_true",help="仅确认这些文件曾一起修改")
    decision.add_argument("--reject",action="store_true",help="拒绝将这条记录用于后续提醒")
    add("checkout","工程作者领取当前工单及原文件","destination",*actor)
    p=add("submit","工程作者交回修改后的完整目录","order","revision",*actor)
    p.add_argument("--summary",required=True)
    p.add_argument("--why",required=True)
    p.add_argument("--accept",required=True,action="append",help="可重复给出可验证的条件")
    add("inspect","独审员用独立原件复原待试用版本","originals","destination",*actor)
    p=add("receive-reviews","独审员等候并领取当前轮试件。只签收件回执，不裁决或执行文件。",
          "data","home","originals","inbox")
    selected=p.add_mutually_exclusive_group(required=True)
    selected.add_argument("--goal",help="仅领取指定的已登记工单")
    selected.add_argument("--current",action="store_true",help="仅限启动时已经登记的这批工单")
    p.add_argument("--wait",type=int,default=0,help="等候秒数 0 至 3600，默认仅查一次")
    for name,desc in (("review-plan","核对异家族本机审阅范围和预算"),
                      ("judge","用已核验的 Qwen3-4B 审查本版全部改动并核对通过版本的回执"),
                      ("addendum-plan","预览新增实测、所引源码和一次补证审阅的授权范围"),
                      ("addendum-review","原独审方单独授权一次补证审阅，或重读已封存结果"),
                      ("account-review","原独审方仅核对已收到的超长存疑答复及用量，不再调用或作出结论"),
                      ("report-unresolved","仅原独审方登记审阅中断且结果与用量未知，不重发、不结算、不作出结论")):
        p=add(name,desc,"trial","tested","checks",*actor)
        p.add_argument("--method",action="append",required=True)
        p.add_argument("--log",type=path,action="append",required=True)
        if name=="account-review":
            p.add_argument("--engine",type=path,required=True,help="原独审引擎目录，用于排除在途调用")
            p.add_argument("--receipt-sha256",required=True,help="独立保存的原始响应文件 SHA-256")
            continue
        if name=="report-unresolved":
            p.add_argument("--engine",type=path,required=True,help="首次调用的原引擎目录，不能使用同指纹副本")
            p.add_argument("--assignment-sha256",required=True,help="原签署接件文件的独立留存 SHA-256")
            p.add_argument("--plan-sha256",required=True,help="原计划文件的独立留存 SHA-256")
            p.add_argument("--confirm-stopped",action="store_true",required=True,
                           help="本人已独立确认原进程终止且未取得答复。不能仅凭缺件或空闲锁推断")
            continue
        if name.startswith("addendum-"):
            p.add_argument("--cite",action="append",required=True,help="试用件相对路径:首行-末行。核对包留存引用文件原文")
            p.add_argument("--observation",type=path,required=True,help="本版新增实测的纯文本记录")
            if name=="addendum-review":
                p.add_argument("--grant",required=True,help="独立核对过的 addendum-plan 授权摘要")
        else:
            p.add_argument("--joint",action="store_true",
                           help="仅当旧分片已全部核账、没有退回且证据不足，独立授权一次同版整包复核")
        if name in ("judge","addendum-review"):
            p.add_argument("--engine",type=path,required=True)
            p.add_argument("--limit",type=int,required=True,help="授权独审调用数，0 只重读完成记录")
            p.add_argument("--token-limit",type=int,help="独审词元上限。发起补证审阅须与预检 maxTotal 一致")
            p.add_argument("--wait",type=int,default=180,help="核对实际写入的最长等待秒数")
    for name,desc in (("decide","独审员记录真实试用结论与原始日志"),("settle","继续核对本人已经通过的同一版本的实际交付")):
        p=add(name,desc,"trial","tested",*actor)
        p.add_argument("--wait",type=int,default=180,help="等待个人已核准版本的回执，1 至 3600 秒")
        if name=="decide":
            p.add_argument("--decision",required=True,choices=("pass","revise"))
            p.add_argument("--reason",required=True)
            p.add_argument("--method",action="append",required=True)
            p.add_argument("--log",type=path,action="append",required=True)
    return cli.parse_args(["start"] if PACKAGED and len(sys.argv)==1 else None)


def default_space():
    """The quick launch can never resume a project or execute an outstanding order."""
    from stage_e.work_site import apart
    home=Path(os.environ.get("XDG_DATA_HOME",""))
    if not home.is_absolute():
        home=Path.home()/".local"/"share"
    d=home/"zhan"/"personal"
    apart(d,ROOT)
    require(d.resolve()==d, "默认个人目录带有链接。请用 --data 指定独立目录。")
    d.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    require(not os.path.lexists(d) or os.path.lexists(d/"personal.json"),
            "默认位置已占用，未打开。请用 --data 指定个人空间。")
    return d


def serve(a,seal,desktop=None):
    if a.from_personal is not None:
        from stage_e.personal_intake import linked_space
        require(a.data is not None and (a.source is not None or (a.data/"project.json").is_file())
                and not os.path.lexists(a.data/"personal.json"),"请另行指定受托工程目录。")
        with linked_space(a.from_personal,a.data,a.source,a.engineer,a.reviewer) as personal:
            return _serve(a,seal,personal,desktop)
    return _serve(a,seal,None,desktop)


def _serve(a,seal,inbox,desktop):
    import fcntl
    from stage_e.engineering import settings
    from stage_e.project_server import main as server
    require(0<=a.port<=65535 and (not a.link or sys.stdout.isatty()),"请检查端口，一次性连接只能显示在私有终端。")
    d=a.data
    quick=d is None
    if quick:
        require(a.source is a.engineer is a.reviewer is a.orders is None,
                "请用 --data 另行指定本次工程的私有目录。")
        d=default_space()
        if not a.link and not a.browser:
            a.link=sys.stdout.isatty()
            a.browser=not a.link
    create=not os.path.lexists(d)
    personal=quick or (a.source is None and (create or os.path.lexists(d/"personal.json")))
    if getattr(a,"feishu_target",None) is not None or getattr(a,"issue_target",None) is not None:
        require(personal and inbox is None,"仅个人空间能查看独立收件库或管理本机飞书登记。")
    providers=tuple(dict.fromkeys(getattr(a,"quota_provider",None) or ()))
    if providers:
        require(personal,"仅个人空间可启用只读额度查询。")
    approvals = getattr(a, "local_approvals", False)
    if approvals:
        require(personal or (desktop and inbox), "仅个人空间可启用本机权限收件。")
    source = getattr(a, "legacy_source", None)
    evidence = getattr(a,"orca_evidence_sha256",None)
    replay = getattr(a,"orca_replay_sha256",None)
    for pin in (evidence,replay):
        require(pin is None or (source is not None and re.fullmatch("[0-9a-f]{64}",pin)),
                "请同时指定旧工作台快照目录和导出时的 64 位小写 SHA-256。")
    if source is not None:
        require(personal and inbox is None, "旧工作台资料仅可在个人空间中只读打开。")
        from stage_e.legacy_source import source_directory
        from stage_e.work_site import apart
        source = source_directory(source)
        apart(source, d)
        apart(source, ROOT)
    chat = {}
    alternate = getattr(a,"chat_alternate",None)
    crew_local=getattr(a,"crew_local",None)
    crew_calls=getattr(a,"crew_calls",None)
    if crew_local is not None or crew_calls is not None:
        require(personal and alternate is not None and crew_local is not None and crew_calls is not None,
                "本机群答仅供个人空间，需要两套已核验引擎、本机工具和调用次数。")
    if alternate is not None:
        require(personal and a.chat_engine is not None and a.chat_calls is None,
                "请在个人空间同时指定两套本机模型，进入 V9 后再授权回复次数。")
    if getattr(a,"chat_engine",None) is not None or getattr(a,"chat_calls",None) is not None:
        require(a.chat_engine is not None and (a.chat_calls is None or 1 <= a.chat_calls <= 10000),
                "请指定本机对话模型目录，累计上限可设为 1 至 10000 次。")
        require(personal or (desktop and inbox), "本机模型仅供个人空间讨论，请从个人空间启动。")
        if personal or (not a.chat_calls and desktop and inbox and seal):
            from stage_e.offline_assets import verify
            from stage_e.work_site import apart
            apart(a.chat_engine, d)
            primary = verify(a.chat_engine)
            if alternate is not None:
                apart(alternate,d)
                apart(alternate,a.chat_engine)
                apart(alternate,ROOT)
                require(verify(alternate)["fingerprint"]!=primary["fingerprint"],"请选择两套不同的已核验本机模型。")
            if a.chat_calls and desktop and desktop.pending:
                chat = dict(root=a.chat_engine, limit=0, ceiling=a.chat_calls)
            else:
                chat = dict(root=a.chat_engine, limit=a.chat_calls or 0)
                if alternate is not None:
                    chat["alternate"] = alternate
    elif (personal and (quick or desktop and d == desktop.profile)) or (desktop and inbox and seal):
        # Only a fixed, sibling folder. No browser-supplied paths and no network lookup.
        candidate = (desktop.profile if desktop else d).parent/"chat-engine"
        if os.path.lexists(candidate):
            try:
                from stage_e.offline_assets import verify
                from stage_e.work_site import apart
                apart(candidate,d)
                apart(candidate,ROOT)
                verify(candidate)
                chat = dict(root=candidate)
            except (OSError,ValueError):
                print("本机对话模型未通过核验，已继续以记录模式启动。",file=sys.stderr)
    if personal:
        require(a.engineer is a.reviewer is a.orders is None,
                "个人空间不能单独设置工程身份或额度。请用另一新目录开工程项目。")
        if create:
            from stage_e.work_site import fresh
            fresh(d).mkdir(mode=0o700)
        else:
            from verification.review_sources import directory
            directory(d,private=True)
    else:
        from stage_e import text_scope
        if a.source is not None:
            from verification.review_sources import parse,read
            for public in (a.engineer,a.reviewer):
                if public is not None:
                    require(not text_scope.reserved(parse(read(public,4096))),
                            "本机程序须从个人空间启用。不能作为手填身份。")
        config=settings(d,a.source,a.engineer,a.reviewer,a.orders)
        require(desktop is not None or not text_scope.local(config["engineer"],config["reviewer"]),
                "请从个人空间重开本机文字修订工程。")
    os.environ["GENAI_SPANS_DB"]=str(d/"spans.sqlite3")
    with os.fdopen(os.open(d/".running",os.O_NOFOLLOW|os.O_CREAT|os.O_WRONLY|os.O_NONBLOCK,0o600),"wb") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if desktop and not personal:
            desktop.recheck_target(d,inbox)
        if personal:
            from stage_e.personal_space import open_space
            from stage_e.project_server import serve_workspace
            host=open_space(d,create=create)
            host.chat_config=chat
            if crew_local is not None:
                from stage_e.crewvela_service import configure
                host.workbench.crew_config=configure(chat,crew_local,crew_calls)
            if approvals:
                from stage_e.approval_inbox import prepare
                target = host.root/"approval-inbox"
                prepare(target)
                host.workbench.approval_inbox = target
                print("OpenCode 只支持配套拒绝模式插件，请另设 CONSOLE_V9_DENY_ONLY=1。",file=sys.stderr)
                print("本机权限收件已启用，只能拒绝本次。请将插件的 CONSOLE_HOOK_INBOX 指向",target,file=sys.stderr)
            host.workbench.feishu_config=getattr(a,"feishu_target",None)
            host.workbench.issue_config=getattr(a,"issue_target",None)
            host.workbench.quota_providers = providers
            host.workbench.legacy_source = source
            host.workbench.orca_evidence_sha256 = evidence
            host.workbench.orca_replay_sha256 = replay
            if seal is not None:
                host.workbench.trial=seal
            print("个人空间仅记录和讨论。没有工程授权，不派工。按 Ctrl+C 停止。",file=sys.stderr)
            return serve_workspace(host,d/"desk",a.port,open_browser=a.browser,link=a.link,desktop=desktop)
        sys.argv=["stage_e.project_server","--workspace",str(d/"work"),"--organization",str(d/"organization"),
                  "--project",str(d/"samples"),"--reviewer",str(d/"reviewer.json"),"--deliberations",
                  "--engineer",str(d/"engineer.json"),"--order-limit",str(config["orders"]),"--port",str(a.port)]
        if a.browser:
            sys.argv.append("--open-browser")
        if a.link:
            sys.argv.append("--link")
        print(f"本机项目已限定为 {config['orders']} 张工单。作者与独审各自接单。按 Ctrl+C 停止。",file=sys.stderr)
        server(trial=seal,personal=inbox,desktop=desktop,discussion_engine=chat.get("root"))


def orders(d):
    if os.path.lexists(d/"personal.json"):
        from stage_e.personal_space import orders as personal_orders
        return personal_orders(d)
    from batch2_protocol import Refusal
    from stage_e.engineering import settings
    from stage_e.work_site import Site,command
    from verification.review_sources import read,parse
    conf=settings(d,None,None,None,None)
    goals=[]
    for g in sorted((d/"work/goals").glob("g-*")):
        if not re.fullmatch("g-[a-f0-9]{10}",g.name):
            continue
        info=dict(goal=g.name)
        try:
            with command(d,g.name):
                if (g/"acceptance.json").exists():
                    from stage_e.decision_costs import _reader
                    from stage_e.work_site import HEX
                    site=Site(d,g.name,accepted=True)
                    action="已签收"
                    with _reader(site.work/"goals/.requests.sqlite3") as db:
                        head=db.execute("""SELECT request,enabled FROM development_reuse WHERE goal=?
                            ORDER BY rowid DESC LIMIT 1""",(g.name,)).fetchone()
                    if head and head[1]==1 and HEX.fullmatch(head[0]):
                        inbox=site.private/"reuse-requests"
                        if (inbox/(head[0]+".json")).exists() and not any(
                                os.path.lexists(inbox/(head[0]+ext)) for ext in (".sig",".reject")):
                            action="已签收 · 待独审核对共同改动"
                            info["request"]=head[0]
                else:
                    site=Site(d,g.name)
                    if "afterReturn" in site.mandate:
                        info["returnOf"]=site.mandate["afterReturn"]["goal"]
                    returned=site.owner_decision()
                    if returned:
                        action="本人已退回"
                        if returned["successor"]:
                            info["nextGoal"]=returned["successor"]
                    elif (g/"meta.json").exists():
                        action=parse(read(g/"meta.json",32*1024*1024))["status"]
                    elif (g/"approved-plan.json").exists():
                        action="施工准备"
                    else:
                        progress=site.pending_progress()
                        site.current()
                        if progress is None:
                            action="正在交接，请稍后再查"
                        else:
                            action={"author":"等待工程作者","candidate":"工程回件待核对",
                                    "review":"等待独审","reviewReceived":"独审方已接件，等待实测",
                                    "reviewClaimed":"独审方已接件，等待回执",
                                    "reviewHeld":"独审尚无结论","reviewReply":"独审材料待核对",
                                    "reviewUnresolved":"独审结果未知，实际用量未知，不会重派或交付",
                                    "reviewIssue":"独审交回材料需复核","receipt":"等待独审核对实际写入回执",
                                    "processing":"交付待核对"}[progress["step"]]
                            action+=f" · 第 {progress['round']} 轮"
        except (FileNotFoundError,BlockingIOError):
            action="正在交接，请稍后再查"
        except (ValueError,KeyError,TypeError,AttributeError,IndexError,Refusal):
            action="请在 V9 核对委托状态"
        goals.append(dict(info,stage=action))
    return dict(limit=conf["orders"],goals=goals)


def run(a,seal,feishu_ids=("","")):
    from stage_e import engineering as engineers
    from stage_e.work_site import apart
    from batch2_protocol import digest
    from verification import project_review as reviews
    for item in vars(a).values():
        for target in (item if type(item) is list else [item]):
            if isinstance(target,Path):
                apart(target,ROOT)
    command=a.action
    if command=="check":
        return seal.identity() if seal else dict(mode="git")
    if command in ("verify","trial"):
        from verification.delivery_packet import read_packet,trial_copy
        from verification.review_sources import parse,read
        raw=read(a.packet,64*1024*1024)
        trusted=parse(read(a.reviewer,4096))
        if command=="trial":
            return trial_copy(raw,trusted,a.source,a.destination)
        return read_packet(raw,trusted)
    if command=="identity":
        engineers.create(a.home,a.role,a.member,a.family)
        return dict(public=str(a.home/"public.json"),role=a.role)
    if command=="start":
        from contextlib import ExitStack
        from stage_e.workspace_switch import run as start
        state=getattr(a,"feishu_state",None)
        policy=getattr(a,"issue_policy",None)
        with ExitStack() as resources:
            if state is not None or policy is not None:
                data=a.data or default_space()
                require(a.from_personal is None and a.source is None and
                        (not os.path.lexists(data) or os.path.lexists(data/"personal.json")),
                        "仅个人空间能查看独立收件库或管理本机飞书登记。")
                for origin in (state,policy):
                    if origin is not None:
                        require(origin.is_absolute() and origin.resolve(strict=True)==origin,
                                "请提供直接的绝对路径。")
                        apart(origin,data)
                if state is not None:
                    from stage_e.feishu_desk import configure
                    a.feishu_target=configure(state,*feishu_ids)
                    resources.callback(a.feishu_target.close)
                if policy is not None:
                    from stage_e.issue_desk import configure
                    a.issue_target=configure(policy)
                    resources.callback(a.issue_target.close)
            return start(a,seal,serve,default_space)
    if command=="orders":
        return orders(a.data)
    agent=engineers.Operator(a.home,"engineer" if command in ("checkout","submit") else "reviewer")
    if command=="receive-reviews":
        from verification.review_inbox import receive
        return receive(a.data,agent,a.originals,a.inbox,goal=a.goal,wait=a.wait)
    params=(a.data,a.goal,agent)
    if command=="confirm-links":
        return reviews.confirm_links(*params,a.request,sign=a.confirm or a.reject,reject=a.reject)
    if command=="checkout":
        order,groups=engineers.checkout_with_guidance(*params,a.destination)
        result=dict(order=digest(order),round=order["round"],original=order["original"],previous=order["previous"],
                    files=len(order["sources"]))
        if "afterReturn" in order:
            result["afterReturn"]=order["afterReturn"]
            result["checkoutBasis"]="已载入本人退回的版本。请按原话及退回意见修改，仍以最初原件为比较基准。"
        if groups:
            result.update(previouslyChangedTogether=groups,
                          guidance="若本次涉及其中一份，请核对同组文件。共同修改不能证明依赖，不要据此扩大修改范围。")
        return result
    if command=="submit":
        notes=dict(understanding=a.summary,rationale=a.why,acceptance=a.accept)
        return engineers.submit(*params,a.order,a.revision,notes)
    if command=="inspect":
        ref,trial=reviews.inspect(*params,a.originals,a.destination)
        result=dict(trial=ref,**{k:trial[k] for k in ("original","acceptance","outputs","round","understanding","rationale")})
        if "afterReturn" in trial["submission"]:
            result["afterReturn"]=trial["submission"]["afterReturn"]
        return result
    if command=="review-plan":
        return reviews.adjudicate(*params,a.trial,a.tested,a.method,a.log,a.checks,joint=a.joint)
    if command=="account-review":
        return reviews.account_review(*params,a.trial,a.tested,a.method,a.log,a.checks,
                                      engine=a.engine,receipt_sha256=a.receipt_sha256)
    if command=="report-unresolved":
        return reviews.report_unresolved(*params,a.trial,a.tested,a.method,a.log,a.checks,
                                         engine=a.engine,assignment_sha256=a.assignment_sha256,
                                         plan_sha256=a.plan_sha256,confirm_stopped=a.confirm_stopped)
    if command.startswith("addendum-"):
        extra=dict(citations=a.cite,observation=a.observation)
        if command=="addendum-plan":
            return reviews.addendum(*params,a.trial,a.tested,a.method,a.log,a.checks,**extra)
    require(1<=a.wait<=3600,"等待秒数须在 1 至 3600 内。")
    if command in ("judge","addendum-review"):
        if command=="judge":
            func,options=reviews.adjudicate,dict(joint=a.joint)
        else:
            func,options=reviews.addendum,dict(**extra,grant=a.grant)
        from stage_e.offline_inference import InferenceStopped
        try:
            row=func(*params,a.trial,a.tested,a.method,a.log,a.checks,engine=a.engine,
                     limit=a.limit,token_limit=a.token_limit,**options)
        except InferenceStopped as error:
            sys.exit(f"独审中止。{error.reason.value}。请核对原单占用和实际用量，未知用量不得计零，不得重发。")
        if row["decision"]!="pass":
            return row
        print(json.dumps(row,ensure_ascii=False),flush=True)
        print("本版实测和代码审查通过。开始核对实际交付，若中断可用 settle 续办。",file=sys.stderr)
    if command=="decide":
        row=reviews.decide(*params,a.trial,a.tested,a.decision,a.reason,a.method,a.log)
        if a.decision=="revise":
            return row
        print("已提交试用结论，等待核对实际交付。如中断，请沿用同一版本执行 settle。",file=sys.stderr)
    count=reviews.close_delivery(*params,a.trial,a.tested,a.wait)
    return dict(trial=a.trial,receiptsSigned=count,ownerAccepted=False)


def main():
    os.umask(0o077)
    internal=PACKAGED and sys.argv[1:] in (["--installed-text-role"],["--installed-continued-project"])
    if not internal:
        a=arguments()
    # There is no Feishu network client in the desktop process or its children.
    # Only an explicit local binding path permits the two non-secret identifiers.
    local_target=not internal and getattr(a,"feishu_state",None) is not None
    os.environ.pop("FEISHU_APP_SECRET",None)
    feishu_ids=tuple(os.environ.pop(k,"") if local_target else "" for k in ("FEISHU_APP_ID","FEISHU_CHAT_ID"))
    for name in list(os.environ):
        if name.startswith("FEISHU_"):
            del os.environ[name]
    try:
        seal=boot()
        from batch2_protocol import Refusal
        try:
            if internal:
                if sys.argv[1]=="--installed-continued-project":
                    from stage_e.continued_worker import run_child
                else:
                    from stage_e.text_programs import run_child
                result=run_child(seal)
            else:
                result=run(a,seal,feishu_ids)
        except Refusal:
            sys.exit("本次委托未通过核对。请查看 V9 里的权限、工作进度和回执。")
        if result is not None:
            print(json.dumps(result,ensure_ascii=False,indent=2))
    except KeyboardInterrupt:
        print("本次本机操作已停止。已封存的记录保留。",file=sys.stderr)
    except BlockingIOError:
        sys.exit("有操作正在进行。请稍后核对当前状态。")
    except ModuleNotFoundError as e:
        if e.name=="cryptography":
            sys.exit("此操作需要安装了 cryptography 的 Python 3.11 或更新环境。")
        sys.exit("缺少运行组件，请核对安装包及 Python 环境。")
    except FileNotFoundError:
        sys.exit("所需目录、工单或回执尚不可用。请核对路径和工单进度。")
    except (ValueError,OSError,KeyError,AttributeError,TypeError,IndexError,RuntimeError,RecursionError,sqlite3.Error) as e:
        message=str(e) if isinstance(e,ValueError) and re.search("[\u4e00-\u9fff]",str(e)) else "请核对项目权限、原件和所选工单的状态。"
        sys.exit("操作未完成。"+message)


if __name__=="__main__":
    main()
