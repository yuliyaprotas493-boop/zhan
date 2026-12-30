"""《绽》已安装版的真实 Chromium 回归。仅在一次性个人空间里运行。

python -IBu scripts/test_zhan_organization_browser.py --app /.../zhan-project/start.py \
    --output /新的私有目录 --width 390 --case offline
仅 feedback 和 journey 需要 --engine 指向本机已核验目录。分别在界面允许 4、6 次。
"""

import argparse
from contextlib import contextmanager, suppress
import json
import os
from pathlib import Path
import pty
import re
import select
import signal
import subprocess
import sys
import tempfile
import time
import traceback
from urllib.parse import urlsplit

CASES = {
    "routinesindex": "任务页例程汇总、设置及重启恢复",
    "ownertabs": "跨窗口处理冲突、保留草稿、撤回原文和断开",
    "shortcuts": "从工作台搜索直接进入目标、原地选择数据、断开及重启",
    "snapshots": "本人选择真实文件、两类读数、处置留存、拒绝危险输入与断开释放",
    "replaycopy": "断线后换选同源事件，拒绝迟到确认，跨页、断档和重启续读",
    "hookguide": "从未开启到七路本机插件协议拒绝、归档和接入指引",
    "approvals": "本机插件权限收件、飞书离线提醒、拒绝一次与重启归档",
    "shelves": "四个话题长稿与浏览器真实存储配额不足恢复",
    "reviewrepair": "实际退回、限定返工与按新摘要复审后查看交付原件",
    "reviewfile": "原生门下误判、复算提示、原附件完整读取与下载",
    "orcacopy": "旧版隔离目标手选、摘要不符拒绝、核对及释放，重启不保留",
    "cobrowse": "本机双窗共读、授权滚动、撤销和切换时释放",
    "prioritize": "双窗口离线暂停、恢复、移到队首、持久化和按原请求唯一投递",
    "quotaseries": "七项订阅在明确禁用连接器的本机逐项查询，验证地区、清除和重启",
    "quotaaccess": "手选七家旧快照，验证未授权时不发起订阅读取与清除",
    "fundingcheck": "原版隔离账本的署名、按币种费用、摊销与差额核对",
    "watchloop": "原版巡检报告、推送恢复、同一目录暂离与恢复后的自动重读",
    "leaseorder": "双窗发送中关窗、早先暂停消息恢复、原回执和后续投递",
    "patrolmail": "真实等待前台巡检，两种失联只查已派发请求，不做人工补查",
    "inspectmail": "丢掉登记前后两种回包，原请求单次只查回执，不重发",
    "sleepack": "窗口休眠期间后续消息替换回执，恢复后核对第一笔",
    "delegate": "群内按职责分派、负责人汇总、追踪水位和保留主人决定",
    "members": "真实成员的工作偏好、私有笔记、版本恢复、定时例程与重启",
    "savings": "长文实际输入对照、原文归档与重启撤回",
    "intakeflow": "原版 Worker 经隔离队列、只读工单分页导出和飞书解析器接入",
    "directinbox": "本机飞书登记与撤销，真实 Worker 和本机收件库直接进入 V9",
    "firstwork": "新账户从七席到承办 BOT，经工作记录打开交办，无本机模型也能解释准备步骤，从不偷偷执行",
    "ownercontrol": "点名户部并停止本机核算，改交礼部起草通知，按经核对原稿验收，中断单不重发",
    "evolve": "本机模型按席逐条独审写法，核对真实回填、同类任务效果与撤回",
    "ownerlearn": "签收个人原稿后选用写法，再办不同任务，核对两位长期成员各自的贡献和撤回记录",
    "ownerwork": "真实本机任务从一句话交给成员办理，原生审查、用量、原稿和隔离测试用户签收",
    "approvalbreakdown": "超过可见 48 行的按线路与状态核对，原插件拒绝回执与重启",
    "freshprobe": "五段保鲜核对、导出和重新选入",
    "payments": "支付宝模拟扣款与退款定位、按人对账、下载核对单和重启恢复",
    "costsplit": "原始成本分页提取、银行流水拆给两人并核对余额",
    "analytics": "Claude Analytics 按用户、服务账号和归属未明行核对原件、分摊与重启",
    "anthropic": "Anthropic 组织成本美分原件、工作区分组、两人分摊与重启核对",
    "bills": "在浏览器核对 FOCUS 账单并手工归属成员，分币种与冲减记账",
    "localusage": "原生办理与审查用量逐笔核对后手选导入",
    "orcalanes": "六条本机原生线路分别领取、暂停、复核、恢复及重启后核账",
    "crewresults": "从旧 CrewVela 原生对话与回执按问题和成员核对实际回答、拒绝或缺件",
    "localcrew": "原 CrewVela 客户端进程的真实本机请求、拒绝、回复和逐字节核对",
    "qwenacp": "原生 Qwen Code 通过 ACP 与离线推理通信，核对握手、拒绝、回执和用量",
    "localacp": "四种真实本机 OpenCode 结果、限额拒绝及原文匹配",
    "autohandoff": "一次明确委托后由服务依次转交及回传，离开页面与重启后核实两份证据",
    "roundtrip": "两个成员按同一条转交来回核对，正文未丢，真实回执定位",
    "queue": "任务队列按成员核对状态、优先与暂停、真实多人回复和停止",
    "modelroute": "分成员选用已核验本机模型、共用上限、重启后按明确偏好切换",
    "guide": "本机模型、成员偏好、话题水位、审批和自动摘录、撤回与重启",
    "inboxes": "同区文件原件、本人取回、逐成员转交、重启及逐字节核对",
    "stream": "双窗口事件连接中断后续读和去重",
    "freeze": "浏览器冻结窗口后交接实时推送、原窗口接回与逐条对账",
    "lessonflow": "用实际分组结果核对答复，限用一次并撤回个人做法",
    "handovers": "本机模型读取一版席位资料、群内转交另一人及重启核对",
    "carry": "两个独立工作台用收件申请离线传送原件，一次性接收和取消",
    "samewords": "另一窗口同文提交不清本页自己的草稿",
    "grantgap": "推送和列表均不可达，错过撤权与恢复后的草稿和消息隔离",
    "ordered": "两窗口两话题，加密队首离线时按顺序自动恢复投递",
    "reclaimed": "排队期间改稿、取回原文、兄弟窗口解锁和副本清除",
    "rtc": "同网直连可用性和受限时的离线入口，两端配对另见 paired 字段",
    "pair": "两份独立安装空间的同网配对、拒收、原件校验、反向发送和撤销",
    "web": "离线网页、无脚本和外部请求、本人操作与切换标签自动撤回",
    "intake": "旧版工单和飞书消息副本、加密提问草稿与已有待办核对",
    "seatdocs": "群内席位资料、版本恢复、成员隔离、记忆审计和重启回读",
    "replay": "真实 Orca 事件副本三阶段补读与断档保护",
    "delivery": "发件箱连接中断、跨窗口接管、单次补投、死信取回及重启回读",
    "evidence": "隔离导出的旧版目标、步骤依赖与真实未审状态",
    "updates": "两个对话窗口共享事件更新，服务重启后保留真实记录",
    "offline": "组织名册、笔记、草稿隔离、送达前后中断核对和重启恢复",
    "contacts": "七席职责、成员用量、设备读数、触摸与鼠标涂黑、原图保护",
    "writing": "模板保存、编辑、归档找回、草稿保护、三份材料对照和下载",
    "departments": "按职能找群、单独建同名群、原群找回和成员隔离",
    "files": "目录筛选、搜正文、选行、对照、重组群聊和原想法回顾",
    "manage": "技能起草、群聊筹备、多人点名、改名、置顶和归档恢复",
    "navigation": "键盘与触摸、跨页搜索、活动清单、权限撤销和恢复",
    "branches": "收藏、另聊出处、蜂群计划与群聊隔离",
    "pending": "读取期间编辑、超长文件保护、撤销清空和筹备草稿续接",
    "board": "从原话建待办、约定与交接、换负责人、重启与恢复",
    "todos": "跨话题查找对话待办、按人筛选、原位处理、起草和重启",
    "receipts": "研讨计划未送达、分支回执丢失及核对前编辑",
    "quoting": "引用途中延迟和回执丢失，核对期间保留收件人和出处",
    "teamwork": "连续点名、同职能消歧、交接后按原班人马新建蜂群和历史隔离",
    "feedback": "本机两人回复、反馈、取消队列、占用核对和重启",
    "journey": "本机单聊、三人研讨、群聊点名、引用追问和额度耗尽",
}
MODEL_CASES = {"autohandoff","ownerwork","ownercontrol","ownerlearn","evolve","roundtrip","queue","modelroute","feedback", "journey", "guide", "savings", "handovers", "lessonflow", "delegate"}
API = "/api/stage-e/"
LINK = re.compile(rb"http://127[.]0[.]0[.]1:[0-9]+/stage-e-genui.html#launch=[A-Za-z0-9_-]{43}")
POSTS = {"launch", "dialogue", "dialogue/group", "dialogue/resolve", "dialogue/search",
         "dialogue/activity", "dialogue/marks", "dialogue/organize", "dialogue/templates"}


def options():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--width", type=int, default=390)
    parser.add_argument("--browser-engine", choices=("chromium","firefox"),default="chromium",
                        help="使用已安装的 Playwright 浏览器，保留浏览器默认联网与隐私策略")
    parser.add_argument("--case", choices=CASES, required=True)
    parser.add_argument("--engine", type=Path)
    parser.add_argument("--crew-reports",nargs=2,type=Path)
    parser.add_argument("--acp-reports",nargs=4,type=Path)
    parser.add_argument("--alternate-engine", type=Path)
    parser.add_argument("--review-at-acceptance",action="store_true",help="evolve 案例中显式将一次写法审核和本人签收一起授权")
    parser.add_argument("--retain-test-home",type=Path,help="仅 ownerlearn、evolve 可指定全新私有测试目录，供独立复核本次合成用户原账。")
    parser.add_argument("--crew-results",type=Path,nargs="+",help="仅 crewresults 需要两份或三份本次隔离试验的原始目录")
    parser.add_argument("--legacy-source", type=Path,help="仅用本次测试自建的脱敏旧版投影目录")
    parser.add_argument("--orca-evidence-sha256")
    parser.add_argument("--intake-fixture",type=Path,help="含本轮自建外部工单和飞书副本")
    parser.add_argument("--replay-fixture",type=Path,help="自建 baseline、added、gap 事件导出测试组")
    parser.add_argument("--threads",type=int,choices=(1,2,4),default=1,help="journey 案例的本机推理线程")
    args = parser.parse_args()
    if args.browser_engine!="chromium" and args.case in ("freeze","sleepack"):
        parser.error("生命周期检查需要 Chromium 原生控制接口。")
    if args.review_at_acceptance and args.case!="evolve":
        parser.error("--review-at-acceptance 仅适用于 evolve")
    if args.retain_test_home and (args.case not in ("ownerlearn","evolve") or not args.retain_test_home.is_absolute()):
        parser.error("仅 ownerlearn、evolve 可指定本机绝对路径，用于保留全新测试目录。")
    if (args.case=="crewresults")!=bool(args.crew_results) or (args.crew_results and len(args.crew_results) not in (2,3)):
        parser.error("仅 crewresults 需要两或三份本机原始目录。")
    if (args.case=="localcrew")!=bool(args.crew_reports):
        parser.error("仅 localcrew 需要两份本机报告。")
    if (args.case in ("localacp","qwenacp"))!=bool(args.acp_reports):
        parser.error("仅 localacp、qwenacp 需要四份真实本机报告。")
    if args.case=="intake" and not args.intake_fixture:
        parser.error("请提供自建工单测试组。")
    if args.case=="replay" and not args.replay_fixture:
        parser.error("请提供自建的三阶段回放测试组。")
    if args.case=="orcalanes" and (not args.legacy_source or (args.orca_evidence_sha256 is not None and
            not re.fullmatch("[0-9a-f]{64}",args.orca_evidence_sha256))):
        parser.error("六线核对要提供试验原件目录，指定安装时挂载还要提供完整的独立摘要。")
    if args.case in ("evidence","reviewfile","reviewrepair") and not (args.legacy_source and re.fullmatch("[0-9a-f]{64}",args.orca_evidence_sha256 or "")):
        parser.error("请提供本次自建的隔离目标副本目录和原始摘要。")
    if (args.case in MODEL_CASES) != bool(args.engine):
        parser.error("仅本机模型场景须指定 --engine。")
    if (args.case in ("modelroute","ownerwork","ownerlearn","evolve","ownercontrol")) != bool(args.alternate_engine):
        parser.error("仅 modelroute、ownerwork、ownerlearn、evolve、ownercontrol 需要第二个本机模型目录。")
    if args.threads!=1 and args.case!="journey":
        parser.error("只有 journey 可选本机推理线程数。")
    if not __debug__ or args.width <= 0:
        parser.error("请启用断言并使用正数宽度。")
    return args


@contextmanager
def launch(app, home, env, engine, row, source=None, pin=None, replay=None, *, approvals=False, alternate=None):
    """Keep the one-use handoff in memory and drain no raw child logs into the report."""
    master, slave = pty.openpty()
    started = time.monotonic()
    try:
        args = [app, "start", "--link"]
        if row.get("offlineSources"):
            # The installed reader rejects this connector path before importing
            # any adapter. Also refuse to run with the system connector present.
            if Path("/opt/muse/skills/custom-connector-setup/bin/dynamic_credentials.py").exists():
                raise RuntimeError("须在未安装系统连接器的隔离环境运行。")
            env=dict(env,CONNECTOR_PROXY_BIN="disabled")
            for provider in row["offlineSources"]:
                args+=["--quota-provider",provider]
        if row.get("directInboxes"):
            from zhan_organization_cases_direct import connections
            more,env=connections(app,home,env,row)
            args+=more
        if approvals:
            args += ["--local-approvals"]
        if source:
            args += ["--legacy-source", source.resolve(strict=True)]
        if pin:
            args += ["--orca-evidence-sha256",pin]
        if replay:
            args += ["--orca-replay-sha256",replay]
        if engine:
            args += ["--chat-engine", engine]
        if alternate:
            args += ["--chat-alternate", alternate.resolve(strict=True)]
        with os.fdopen(slave, "wb") as terminal:
            proc = subprocess.Popen(args, cwd=home, env=env, stdin=subprocess.DEVNULL,
                                    stdout=terminal, stderr=subprocess.DEVNULL)
        try:
            pending = b""
            while proc.poll() is None:
                remaining = started + 240 - time.monotonic()
                if remaining <= 0 or not select.select([master], [], [], remaining)[0]:
                    raise TimeoutError("本机启动超时")
                lines = (pending + os.read(master, 4096)).split(b"\n")
                pending = lines.pop()
                for line in lines:
                    if LINK.fullmatch(line.strip()):
                        row["launchSeconds"] = round(time.monotonic() - started, 2)
                        yield line.strip().decode("ascii")
                        return
            raise RuntimeError("启动中断")
        finally:
            if proc.poll() is None:
                proc.send_signal(signal.SIGINT)
            try:
                proc.wait(timeout=80)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
                raise
            finally:
                row["exit"] = proc.returncode
            if sys.exc_info()[0] is None:
                assert proc.returncode == 0
    finally:
        os.close(master)


class Controls:
    def __init__(self, ctx, url, home, dest, row, case):
        self.ctx, self.home, self.dest, self.row = ctx, home, dest, row
        self.width, self.fresh = row["width"], row["phase"] == "fresh"
        self.origin = "http://" + urlsplit(url).netloc
        self.allowed = POSTS.copy()
        if case in ("members","guide","savings","routinesindex","modelroute"):
            self.allowed.update(("dialogue/preferences", "dialogue/routines"))
        self.allowed.add("dialogue/incidents")
        self.allowed.add("dialogue/context")  # 进入「待我定」时读取候选，不代表批准
        if case in ("snapshots","shortcuts","approvals","ownertabs"):
            self.allowed.add("dialogue/audit")
        if case=="shortcuts":
            self.allowed.add("dialogue/replay")
        if case in ("fundingcheck","freshprobe","localusage","bills","quotaaccess","quotaseries","payments","costsplit","anthropic","analytics"):
            self.allowed.update(("dialogue/snapshots","dialogue/funding","dialogue/sources","dialogue/device"))
        if case in ("snapshots","shortcuts","ownertabs"):
            self.allowed.update(("dialogue/snapshots","dialogue/funding","dialogue/sources","dialogue/device",
                                 "channel-desk/decide"))
        if case=="watchloop":
            self.allowed.update(("dialogue/device","dialogue/sources","dialogue/audit","dialogue/snapshots"))
        if case in ("approvals","hookguide","approvalbreakdown"):
            self.allowed.add("dialogue/approvals")
        if case=="directinbox":
            self.allowed.update(("dialogue/feishu","dialogue/issues"))
        if case in ("intake","intakeflow","directinbox"):
            self.allowed.add("dialogue/board")
        if case in ("delegate","journey","shortcuts","snapshots","feedback","handovers","queue","navigation"):
            self.allowed.add("dialogue/jobs")
        if case=="delegate":
            self.allowed.update(("dialogue/handoffs","dialogue/routines"))
        if case in ("ownerwork","ownerlearn","evolve","ownercontrol","firstwork"):
            self.allowed.update(("dialogue/goals","dialogue/jobs","dialogue/board","dialogue/lanes"))
        if case=="orcalanes":
            self.allowed.add("dialogue/lanes")
        if case in ("localacp","qwenacp","localcrew","crewresults","orcalanes"):
            self.allowed.update(("dialogue/snapshots","dialogue/device","dialogue/jobs","dialogue/board"))
        if case in ("roundtrip","autohandoff"):
            self.allowed.update(("dialogue/handoffs","dialogue/jobs"))
        if case=="handovers":
            self.allowed.update(("dialogue/documents","dialogue/handoffs"))
        if case=="seatdocs":
            self.allowed.update(("dialogue/documents","dialogue/audit"))
        if case in ("replay","replaycopy"):
            self.allowed.add("dialogue/replay")
        if case in ("evidence","orcacopy","reviewfile","reviewrepair"):
            self.allowed.add("dialogue/evidence")
        if case=="inboxes":
            self.allowed.add("dialogue/transfers")
        if case in MODEL_CASES:
            self.allowed.update(("dialogue/connection", "dialogue/stop", "dialogue/seen"))
        if case in ("lessonflow","journey"):
            self.allowed.add("dialogue/lessons")
        if case in ("files","lessonflow"):
            self.allowed.update(("deliberations", "deliberations/events"))
        if case in ("board","teamwork","todos","feedback"):
            self.allowed.add("dialogue/board")
        ctx.route("**/*", self.guard)
        ctx.route_web_socket("**/*", self.stop_socket)
        self.p = ctx.new_page()
        self.p.on("pageerror", lambda e: row["errors"].append(type(e).__name__))
        self.p.on("dialog", lambda d: d.accept() if d.type == "beforeunload" else d.dismiss())
        self.p.set_default_timeout(45000)
        self.inp = self.p.get_by_role("textbox", name="对话草稿")
        self.log = self.p.get_by_role("log", name="消息记录")
        self.aside = self.p.locator("aside.drawer")
        self.dialog = self.p.get_by_role("dialog")

    def guard(self, route):
        request = route.request
        url = urlsplit(request.url)
        if ("http://" + url.netloc == self.origin and url.scheme == "http"
                and "token=" not in url.query.lower() and not url.fragment):
            if request.method in ("GET", "HEAD"):
                return route.continue_()
            if request.method == "POST" and url.path.startswith(API):
                name = re.sub(r"^deliberations/d-[0-9a-f]{24}/events$", "deliberations/events",
                              url.path.removeprefix(API))
                if name in self.allowed:
                    self.row["posts"].append(name)
                    return route.continue_()
        self.row["blocked"].append(request.method)
        route.abort()

    def stop_socket(self, socket):
        self.row["blocked"].append("WebSocket")
        socket.close()

    def start(self, url):
        self.p.goto(url, wait_until="commit")
        self.btn("和Muse对话").wait_for()
        assert not urlsplit(self.p.url).fragment
        assert self.api("integration")["liveDispatch"] is False
        self.row["liveDispatch"] = False

    def btn(self, label, scope=None):
        return (scope or self.p).get_by_role("button", name=label, exact=True).first

    def tap(self, label, scope=None):
        target = self.btn(label, scope)
        if self.width < 880 and self.row.get("input")!="mouse":
            target.tap()
        else:
            target.click()

    def start_chat(self):
        if self.width < 880:
            self.tap("和Muse对话")

    def prepare_group(self, label, *people):
        self.tap("新对话")
        self.tap("发起群聊", self.dialog)
        self.dialog.get_by_role("textbox", name="群聊名称").fill(label)
        for who in people:
            self.dialog.locator(".org-choice").filter(has_text=who).first.click()

    def leave(self):
        if self.width < 880:
            self.tap("返回上一页")

    def menu(self, label):
        self.tap("菜单与对话")
        self.tap(label, self.aside)

    def shot(self, name):
        self.p.wait_for_timeout(370)
        url = urlsplit(self.p.url)
        assert not url.fragment and not url.query and url.scheme + "://" + url.netloc == self.origin
        width, height, scroll = self.p.evaluate("[innerWidth, innerHeight, document.documentElement.scrollWidth]")
        self.row["viewport"] = [width, height]
        self.row["maxOverflow"] = max(self.row.get("maxOverflow", 0), scroll - width)
        assert not re.search(r"#launch=|https?://127[.]0[.]0[.]1:|/(?:tmp|workspace|home)/",
                             self.p.locator("body").inner_text())
        self.p.screenshot(path=self.dest / (name + ".png"))
        self.row["shots"].append(name)
        assert scroll <= width
        print(self.row["phase"], name, flush=True)

    def api(self, suffix):
        return self.p.evaluate("""async path => {
          const reply = await fetch(path, {cache:'no-store'});
          if (!reply.ok) throw new Error('读取失败');
          return await reply.json();
        }""", API + suffix)

    def usage(self):
        return self.api("dialogue")["usage"]

    def record_usage(self, name, usage=None):
        self.row[name] = usage_counts(usage if usage is not None else self.usage())
        return self.row[name]

    def finish(self, model):
        state = self.api("dialogue")
        projects = len(self.api("workspaces")["workspaces"])
        assert not projects
        if not model:
            assert not state["usage"]["used"] and not state["usage"]["reserved"]
        self.row.update(rooms=len(state["rooms"]), turns=sum(r["revision"] for r in state["rooms"]),
                        usage=usage_counts(state["usage"]), projects=projects)


def usage_counts(usage):
    values = {key: usage[key] for key in ("limit", "used", "remaining", "running", "reserved",
                                          "answered", "unknown", "prompt", "completion", "threads")}
    assert all(type(n) is int and n >= 0 for n in values.values())
    return dict(values, connected=bool(usage["model"]), available=bool(usage["available"]))


def run_case(browser, args, home, env, row, case, *, native=False):
    width = row["width"]
    dest = args.output / row["phase"]
    dest.mkdir(mode=0o700)
    source=None if args.case=="localusage" or (args.case=="orcalanes" and not args.orca_evidence_sha256) else args.legacy_source
    replay=None
    if args.case=="watchloop":
        source=home/"watchloop"
        source.mkdir(mode=0o700,exist_ok=True)
    if args.case=="replay":
        from hashlib import sha256
        name={"fresh":"baseline","restart":"added","gap":"gap"}[row["phase"]]
        source=home/"replay"
        source.mkdir(mode=0o700,exist_ok=True)
        raw=(args.replay_fixture/name/"orca-replay.json").read_bytes()
        (source/"orca-replay.json").write_bytes(raw)
        replay=sha256(raw).hexdigest()
    if args.case=="directinbox":
        row["directInboxes"]=True
    if args.case=="quotaseries":
        row["offlineSources"]=["minimax","minimax-io","glm","glm-cn","opencode-go","qoder","qoder-cn","kimi"]
    with launch(args.app, home, env, args.engine, row, source, args.orca_evidence_sha256, replay,
                alternate=args.alternate_engine if row["phase"]=="fresh" else None,
                approvals=args.case in ("approvals","approvalbreakdown") or
                args.case=="hookguide" and row["phase"]=="restart") as url:
        ctx = browser.contexts[0] if native else browser.new_context(service_workers="block", locale="zh-CN", timezone_id="Asia/Shanghai",
                                  viewport=dict(width=width, height=844 if width >= 390 else 680),
                                  is_mobile=width < 880 and args.browser_engine=="chromium", has_touch=width < 880)
        try:
            ui = Controls(ctx, url, home, dest, row, args.case)
            if native:
                ui.p.set_viewport_size(dict(width=width,height=844 if width>=390 else 680))
                row["input"]="mouse"  # native Chromium profile, no touch or visibility emulation
                assert ui.p.evaluate("innerWidth")==width
            ui.threads=args.threads
            ui.app=args.app
            ui.review_at_acceptance=args.review_at_acceptance
            ui.acp_reports=args.acp_reports
            ui.crew_reports=args.crew_reports
            ui.crew_results=args.crew_results
            ui.intake=args.intake_fixture
            ui.export=args.legacy_source
            ui.pin=args.orca_evidence_sha256
            ui.start(url)
            try:
                case(ui)
                ui.finish(args.case in MODEL_CASES)
            except Exception:
                if args.case not in ("pair","rtc"):  # never capture pending peer codes
                    with suppress(Exception):
                        ui.shot("failed")
                raise
        finally:
            if not native:
                ctx.close()
        assert not row["errors"] and not row["blocked"]
    row["passed"] = True


def exercise(args, result):
    from playwright.sync_api import sync_playwright
    from zhan_organization_cases import offline, navigation, branches, pending, manage
    from zhan_organization_cases import board, receipts, departments, quoting, teamwork, todos
    from zhan_organization_cases_tools import contacts, writing, files
    from zhan_organization_cases_model import feedback, journey
    from zhan_organization_cases_stream import freeze, stream
    from zhan_organization_cases_approval import approvals
    from zhan_organization_cases_sources import snapshots, shortcuts, inspectmail, patrolmail, routinesindex
    from zhan_organization_cases_owner import ownertabs
    from zhan_organization_cases_routing import modelroute
    from zhan_organization_cases_queue import queue
    from zhan_organization_cases_work import ownerwork, ownerlearn, evolve, ownercontrol, firstwork
    from zhan_organization_cases_approval_breakdown import approvalbreakdown
    from zhan_organization_cases_quota import quotaaccess, quotaseries
    from zhan_organization_cases_bill import bills
    from zhan_organization_cases_billing import payments, costsplit, anthropic, analytics
    from zhan_organization_cases_usage import localusage
    from zhan_organization_cases_freshprobe import freshprobe
    from zhan_organization_cases_orca_lanes import orcalanes
    from zhan_organization_cases_crew_results import crewresults
    from zhan_organization_cases_acp import localacp, localcrew, qwenacp
    from zhan_organization_cases_roundtrip import roundtrip
    from zhan_organization_cases_autohandoff import autohandoff
    from zhan_organization_cases_intakeflow import intakeflow
    from zhan_organization_cases_direct import directinbox
    from zhan_organization_cases_replay import replaycopy
    from zhan_organization_cases_hookguide import hookguide
    from zhan_organization_cases_funding import fundingcheck
    from zhan_organization_cases_watch import watchloop
    from zhan_organization_cases_lease import leaseorder
    from zhan_organization_cases_rtc import rtc
    from zhan_orca_local_browser import reviewrepair
    from zhan_organization_cases_orca import orcacopy, reviewfile
    from zhan_organization_cases_cobrowse import cobrowse
    from zhan_organization_cases_delivery import prioritize
    from zhan_organization_cases_restore import (delegate, shelves, sleepack, handovers, lessonflow, ordered, reclaimed, members,
        inboxes, updates, guide, savings, delivery, evidence, seatdocs, replay, samewords, grantgap)
    from zhan_organization_cases_links import carry, pair, web, intake

    case = {f.__name__: f for f in (freshprobe, bills, payments, costsplit, anthropic, analytics, quotaaccess, quotaseries, firstwork, localusage, autohandoff, ownerwork, ownerlearn, evolve, ownercontrol, approvalbreakdown, orcalanes, crewresults, localcrew, localacp, qwenacp, roundtrip, reviewrepair, queue, reviewfile, intakeflow, directinbox, modelroute, ownertabs, replaycopy, hookguide, fundingcheck, watchloop, leaseorder, rtc, orcacopy, cobrowse, prioritize, snapshots, shortcuts, inspectmail, patrolmail, routinesindex, approvals, delegate, shelves, sleepack, freeze, stream, samewords, grantgap, handovers, lessonflow, ordered, reclaimed, members, inboxes, updates, guide, savings, delivery, evidence, seatdocs, replay, carry, pair, web, intake, offline, contacts, writing, files, manage, navigation,
                                  branches, pending, board, receipts, feedback, journey, departments, quoting, teamwork, todos)}[args.case]
    args.app = args.app.resolve(strict=True)
    assert args.app.name == "start.py" and args.app.is_file()
    if args.engine:
        args.engine = args.engine.resolve(strict=True)
        assert args.engine.is_dir()
    from contextlib import nullcontext
    if args.retain_test_home:
        args.retain_test_home.mkdir(mode=0o700,exist_ok=False)
    with (nullcontext(str(args.retain_test_home)) if args.retain_test_home else tempfile.TemporaryDirectory()) as tmp:
        home = Path(tmp)
        env = dict(PATH=os.defpath, LANG="C.UTF-8", HOME=tmp, TMPDIR=tmp, XDG_DATA_HOME=str(home/"data"))
        pkg = json.loads(subprocess.check_output([args.app, "check"], env=env, cwd=home,
                                                stderr=subprocess.DEVNULL, timeout=270))
        assert pkg["mode"] == "linux-project-v1" and re.fullmatch("[0-9a-f]{40}", pkg["revision"])
        assert re.fullmatch("[0-9a-f]{64}", pkg["manifestSha256"]) and type(pkg["files"]) is int
        result["package"] = {key: pkg[key] for key in ("mode", "revision", "manifestSha256", "files")}
        with sync_playwright() as pw:
            lifecycle = args.case in ("freeze","sleepack")
            if lifecycle:
                from zhan_organization_cases_stream import native_lifecycle
                native_lifecycle(pw,env,args,home,result,run_case,case)
            if args.browser_engine=="chromium":
                browser = pw.chromium.launch(executable_path="/usr/bin/chromium", env=env,
                                             args=["--disable-background-networking"])
            else:
                browser = pw.firefox.launch(env=env)
            result[args.browser_engine] = browser.version
            try:
                phases = [] if lifecycle else [("fresh", args.width)]
                if args.case not in ("journey","pair","rtc"):
                    phases.append(("restart", 1280))
                if args.case=="replay":
                    phases.append(("gap",args.width))
                for phase, width in phases:
                    row = dict(phase=phase, width=width, passed=False, posts=[], errors=[], blocked=[], shots=[])
                    result["runs"].append(row)
                    run_case(browser, args, home, env, row, case)
            finally:
                browser.close()


def main():
    os.umask(0o077)
    args = options()
    # Playwright debug output can otherwise include the one-time URL.
    for name in ("DEBUG", "PWDEBUG"):
        os.environ.pop(name, None)
    result = dict(case=args.case, description=CASES[args.case], runs=[], passed=False)
    try:
        args.output.mkdir(mode=0o700)
    except OSError:
        print("请指定可创建的新输出目录。", file=sys.stderr)
        return 2
    try:
        exercise(args, result)
        result["passed"] = True
    except (Exception, KeyboardInterrupt) as error:
        # Playwright tracebacks can include the handoff, DOM text or local filenames.
        frames = traceback.extract_tb(error.__traceback__)
        sites = [f"{f.name}@{f.lineno}" for f in frames if Path(f.filename).parent == Path(__file__).parent]
        result["failure"] = dict(type=type(error).__name__, locations=sites)
        print(args.case, result["failure"], file=sys.stderr)
    (args.output / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n")
    if result["passed"]:
        print("PASS", args.case)
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.exit(main())
