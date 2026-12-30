"""One CrewVela ask through the official OpenCode CLI in an isolated offline workspace.

Run with python3 -IB. Use --denied to verify a real zero budget denial, or
--enable-local --engine <pinned model> to authorize one 64-token CPU generation.
--verify --out <existing> reads private receipts without running any client.
Use --denied --group-sequential only for a single-member native group refusal.
Without --question-file the CLI asks “只回复ok两个字母，不要调用任何工具。”
Only export/crewvela-results.json is intended for the V9 read-only snapshot view.
"""
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys


def main():
    if not sys.flags.isolated or not sys.dont_write_bytecode:
        sys.exit("请用 python3 -IB scripts/zhan_crewvela_local.py 运行。")
    os.umask(0o077)
    os.environ.clear()
    root=Path(__file__).resolve().parents[1]
    sys.path[:0]=[str(root/"backend"),str(root/"scripts")]
    from stage_e.acp_local_provider import WORK
    os.environ.update(PATH="/usr/bin",HOME=WORK)
    from stage_e import crewvela_local as crew
    from stage_e.legacy_source import _document
    from zhan_acp_local import options,_call,_file,_question,_write
    args=options(crew=True,description=__doc__)
    try:
        if args.mode=="verify":
            crew.require(not args.opencode and not args.engine)
            with ExitStack() as stack:
                def read(name):
                    raw=_file(stack,args.out/name,question=True).read(1048577)
                    crew.require(len(raw)<=1048576)
                    return raw
                receipt=read("receipt.json")
                export=read("export/"+crew.EXPORT)
                name,=(args.out/"results").glob("*.json")
                native=read("results/"+name.name)
                crew.require(_document(native)["id"]==name.stem)
                question=_question(stack,args.question_file) if args.question_file else None
                crew.verify(_document(receipt),_document(export),native,read("messages.jsonl"),question)
            print(json.dumps(dict(consistent=True,receiptSha256=sha256(receipt).hexdigest(),
                                  exportSha256=sha256(export).hexdigest())))
            return 0
        data=_call(args,crew=True)
        receipt,export=data["receipt"],data["export"]
        native,journal=data["result"].encode(),data["journal"].encode()
        proof=_write(args.out/"receipt.json",receipt)
        public=crew.verify(receipt,export,native,journal)
        folder=args.out/"results"
        folder.mkdir(mode=0o700)
        _write(folder/(_document(native)["id"]+".json"),native)
        _write(args.out/"messages.jsonl",journal)
        dest=args.out/"export"
        dest.mkdir(mode=0o700)
        digest=_write(dest/crew.EXPORT,export)
        print(json.dumps(dict(receiptSha256=proof,exportSha256=digest,**public),ensure_ascii=False))
        if args.mode=="denied":
            return int(not (not public["ok"] and public["local"]["error"]=="budget_denied"))
        return int(not public["ok"])
    except (ValueError,KeyError,TypeError,AttributeError,IndexError,RecursionError,OSError,subprocess.TimeoutExpired) as exc:
        sys.exit(f"本机 CrewVela 已停止（{type(exc).__name__}），请核对不含空格的提问、模型与隔离条件。")


if __name__=="__main__":
    raise SystemExit(main())
