"""Six fixed, independent checks on a validated Orca export. No agent invocation."""
from base64 import b64decode
from collections import Counter
from hashlib import sha256

from verification.review_sources import require
from .dialogue_math import discrepancies

# Same work lines as orca/refresh_orca.py. That collector only reads the external service.
LINES = {
    "main": ("主线", "清点计划和未完成步骤"),
    "research": ("研究", "核对独审人、退回与返工版本"),
    "kernel": ("内核", "复算文本附件里的明确算式"),
    "stream": ("流式界面", "梳理步骤依赖和接续顺序"),
    "console": ("工程控制台", "检查交付材料与本人签收状态"),
    "infra": ("工具与通道", "逐件校验附件字节、摘要与归属"),
}


def _report(summary, details, *, issues=(), references=()):
    return dict(summary=summary, details=details, issues=list(issues), references=list(references))


def _ref(label, digest):
    return dict(label=label, digest=digest)


def _main(data):
    steps = data["steps"]
    attention = {"paused":"已暂停", "failed":"失败", "cancelled":"已取消", "review_required":"等待独审",
                 "review_rejected":"已退回", "reconciliation_required":"需对账",
                 "approval_or_ancestor":"等待批准或上级处理", "ready_recover":"待恢复",
                 "ready":"可开始", "ready_finalize":"待收尾", "waiting":"等待中"}
    open_rows = [f'步骤 {n}　{attention[s["state"]]}'
                 for n,s in enumerate(steps,1) if s["state"] != "accepted"]
    return _report(f'{len(steps)} 个步骤，{len(open_rows)} 个尚未完成',
                   [f'计划第 {data["planRevision"]} 版，原目标调度 {data["dispatchCount"]} 次。', *open_rows])


def _research(data):
    methods, returned = Counter(), 0
    details, refs = [], []
    for n, step in enumerate(data["steps"],1):
        for item in step.get("returns", ()):
            returned += 1
            label = "模型" if item["method"] == "model" else "人工"
            result = "有条件退回" if item["decision"] == "conditional" else "拒绝"
            details.append(f'步骤 {n}　作者在第 {item["claimRevision"]} 版领取，门下{label}在第 {item["revision"]} 版{result}。')
            if step.get("outputDigest"):
                changed = item["outputDigest"] != step["outputDigest"]
                details.append("现稿与该退回稿的摘要不同。" if changed else "现稿与该退回稿的摘要相同。")
            refs.append(_ref(f'步骤 {n} 第 {item["revision"]} 版退回稿', item["outputDigest"]))
        if review := step.get("review"):
            require(review["reviewer"] != step["seat"] and review["revision"] == step["revision"]
                    and review["outputDigest"] == step["outputDigest"] and review["decision"] == "approve")
            methods[review["method"]] += 1
            label = "模型" if review["method"] == "model" else "人工"
            details.append(f'步骤 {n} 第 {step["revision"]} 版　原件记载门下{label}审核通过。')
            refs.extend((_ref(f'步骤 {n} 审核稿', review["outputDigest"]), _ref(f'步骤 {n} 审核依据', review["evidenceDigest"])))
    return _report(f'模型审核通过 {methods["model"]} 项，人工通过 {methods["operator"]} 项，退回 {returned} 次',
                   details, references=refs)


def _kernel(data):
    checked, issues, details = 0, [], []
    for n, file in enumerate(data["files"],1):
        if file["kind"] not in ("txt","md","markdown") or file["size"] > 65536:
            details.append(f"附件 {n} 非小型文本，未复算。")
            continue
        checked += 1
        text = b64decode(file["base64"],validate=True).decode("utf-8-sig")
        problems = discrepancies(text)
        issues.extend(f'附件 {n} 第 {file["revision"]} 版　{issue}' for issue in problems)
    if checked:
        details.append("只检查能识别的明确等式，每份最多列三处。未发现矛盾也需要人工核实。")
    if issues:
        summary = f"发现 {len(issues)} 处算式矛盾，请核对原审核结论"
    elif checked:
        summary = f"检查了 {checked} 份文本，未发现明确的算式矛盾"
    else:
        summary = "没有可复算的文本附件"
    return _report(summary, details, issues=issues)


def _stream(data):
    steps, layers = data["steps"], {}
    edges = sum(len(s["depends"]) for s in steps)
    waiting, details = 0, []
    while len(layers) < len(steps):
        remaining = [i for i,s in enumerate(steps) if i not in layers and all(d in layers for d in s["depends"])]
        require(remaining)
        for i in remaining:
            deps = steps[i]["depends"]
            layers[i] = 1 + max((layers[d] for d in deps), default=0)
            pending = [str(d+1) for d in deps if steps[d]["state"] != "accepted"]
            if pending:
                waiting += 1
                details.append(f'步骤 {i+1}　尚待步骤 {"、".join(pending)} 完成。')
    depth = max(layers.values())
    order = ["第 %d 批　步骤 %s" % (level, "、".join(str(i+1) for i,l in layers.items() if l==level))
             for level in range(1,depth+1)]
    return _report(f"{edges} 条依赖，按先后分 {depth} 批，{waiting} 项仍等前置步骤",
                   ["按依赖推导的接续顺序，不代表实际执行时间。", *order, *details])


def _console(data):
    phase = {"ready":"待开始", "waiting":"等待处理", "blocked":"已受阻",
             "waiting_user_acceptance":"等待本人验收", "user_accepted":"记录显示本人已验收", "completed":"原流程已完成"}
    linked = {f["step"] for f in data["files"]}
    absent, pending = [], []
    for i, step in enumerate(data["steps"]):
        if step["state"] != "accepted":
            continue
        if "delivery" in step and step["delivery"]["phase"] != "candidate":
            pending.append(f"步骤 {i+1} 的工程交付未处于候选状态。")
        if i not in linked and "delivery" not in step:
            absent.append(f"步骤 {i+1} 的附件或工程交付未随副本提供。")
    return _report(f'{phase[data["phase"]]}，{len(linked)} 个步骤附有文件',
                   ["这里只核对副本中的交付记录，不会替本人签收。", *absent, *pending])


def _infra(data):
    total, matched, details, refs = 0, 0, [], []
    for i, file in enumerate(data["files"],1):
        step = data["steps"][file["step"]]
        raw = b64decode(file["base64"],validate=True)
        checksum = sha256(raw).hexdigest()
        require(len(raw)==file["size"] and checksum==file["sha256"] and file["revision"]==step["revision"]
                and file["outputDigest"]==step["review"]["outputDigest"])
        matched += int(checksum == step["outputDigest"])
        total += len(raw)
        details.append(f'附件 {i}　步骤 {file["step"]+1} 第 {file["revision"]} 版，{len(raw)} 字节。')
        refs.append(_ref(f"附件 {i} SHA-256", checksum))
    if refs:
        details.append(f"{matched} 份附件与对应审核稿逐字节一致。独立附件的摘要可能不同。")
    return _report(f"已核对 {len(refs)} 份附件，共 {total} 字节" if refs else "原件没有随附文件",
                   details, references=refs)


CHECKS = dict(main=_main, research=_research, kernel=_kernel, stream=_stream, console=_console, infra=_infra)
