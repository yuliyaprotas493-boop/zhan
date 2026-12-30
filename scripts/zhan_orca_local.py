"""Run a single, explicitly authorized native Orca text goal on pinned local models.

Run from the source checkout with python3 -IB. The owner supplies the complete,
private manual goal contract, including authorizationRef, limits and deadline.
No provider login, subscription, chat allowance, tools, signing or user acceptance.
With --out, use the original exporter and open orca-evidence.json in personal V9
using its printed SHA-256. Both pinned models belong to the Qwen family.
"""
import argparse
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory


REPO=Path(__file__).resolve().parents[1]


def arguments():
    parser=argparse.ArgumentParser(description=__doc__)
    action=parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--check",action="store_true",help="核对合约和模型，无推理、监听或目标登记")
    action.add_argument("--enable-local",action="store_true",help="明确授权本次使用指定本机模型")
    parser.add_argument("--isolated-root",required=True,type=Path,help="新建的私有隔离目录，必须尚不存在")
    parser.add_argument("--contract",required=True,type=Path,help="本人已授权的原始单步文字目标 JSON，权限 0600")
    parser.add_argument("--author-engine",required=True,type=Path,help="作者本机模型的绝对目录")
    parser.add_argument("--review-engine",type=Path,help="另一套本机模型的绝对目录，须明确启用门下审查")
    parser.add_argument("--auto-review",action="store_true",help="在次数上限内授权门下进行原生模型审查")
    parser.add_argument("--review-arithmetic",action="store_true",help="允许门下同时接收本机复算发现的算式差异")
    parser.add_argument("--max-calls",type=int,required=True,choices=range(1,9),help="总推理次数上限，含审查和返工")
    parser.add_argument("--repair-limit",type=int,default=0,choices=range(4),help="原生模型退回后的返工上限")
    parser.add_argument("--threads",type=int,default=4,choices=(1,2,4))
    parser.add_argument("--attach-accepted-output",action="store_true",help="仅把本版已审通过的原文作为本机文本附件")
    parser.add_argument("--out",type=Path,help="既有私有空目录，可选导出 V9 只读证据")
    return parser.parse_args()


def run(args):
    from stage_e.orca_local_bridge import Engine,require
    from stage_e.orca_local_goal import Goal,contract_at
    import export_orca_evidence as exporter

    root=args.isolated_root
    require(args.enable_local is not args.check and root.is_absolute() and root.resolve()==root
            and root.parent.is_dir() and not os.path.lexists(root) and not root.is_relative_to(REPO))
    require(args.auto_review==(args.review_engine is not None)
            and (args.auto_review or not (args.repair_limit or args.attach_accepted_output or args.review_arithmetic)))
    contract=contract_at(args.contract)
    require(contract["maxDispatches"]>=1+args.repair_limit
            and args.max_calls>=(2*(1+args.repair_limit) if args.auto_review else 1))
    engines=dict(author=Engine.open(args.author_engine))
    if args.auto_review:
        engines["review"]=Engine.open(args.review_engine)
        require(engines["review"].fingerprint!=engines["author"].fingerprint)
    require(all(not root.is_relative_to(e.root) for e in engines.values()))
    if args.out:
        exporter.private(args.out)
        require(not any(args.out.iterdir()) and not root.is_relative_to(args.out)
                and not args.out.is_relative_to(REPO)
                and all(not args.out.is_relative_to(e.root) for e in engines.values()))
    if args.check:
        return dict(checked=True,calls=0,models={k:e.name for k,e in engines.items()},familyVerified=False)
    goal=Goal(root,args.contract,engines,auto_review=args.auto_review,repair_limit=args.repair_limit,
              review_arithmetic=args.review_arithmetic)
    result=goal.run(enable_local=args.enable_local,limit=args.max_calls,threads=args.threads)
    if args.attach_accepted_output and result["outcome"]=="approved":
        result["attachmentSha256"]=goal.attach()
    if args.out:
        result["evidenceSha256"]=exporter.export(root,goal.id,args.out)
    return result


def main():
    if not sys.flags.isolated or not sys.dont_write_bytecode:
        sys.exit("请用 python3 -IB scripts/zhan_orca_local.py 运行。")
    args=arguments()
    os.umask(0o077)
    # This is a separate, short-lived operator command. Never inherit provider
    # routes, agent credentials, existing data roots or model environment flags.
    os.environ.clear()
    binary=REPO/"backend/core-rust/target/release/console-core"
    if not binary.is_file() or not os.access(binary,os.X_OK):
        sys.exit("需要原工程已构建的 console-core。")
    sys.path[:0]=[str(REPO/"backend"),str(REPO/"backend/orca"),str(REPO/"scripts")]
    with TemporaryDirectory(prefix="orca-local-") as private:
        os.environ.update(PATH=os.defpath,LANG="C.UTF-8",HOME=private,TMPDIR=private,
                          CONSOLE_CORE_BIN=str(binary),CONSOLE_DATA_DIR=str(args.isolated_root))
        try:
            result=run(args)
        except Exception as exc:
            sys.exit("本机任务已停止（"+type(exc).__name__+"）。请核对原生目标授权、隔离目录、模型和本次记录。")
        print(json.dumps(result,ensure_ascii=False))


if __name__=="__main__":
    main()
