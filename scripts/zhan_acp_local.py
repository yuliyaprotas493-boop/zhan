"""Run one network-isolated OpenCode 1.19.6 or Qwen Code 0.34.0 ACP check or explicitly budget one local question.

Use python3 -IB from a source checkout on Linux with bubblewrap. No user home,
account or external network is mounted. --check stops before a question and
--denied requires a real 403 without mounting weights. --enable-local mounts only
the specified pinned CPU engine, with one 64-token generation, never a retry.
Use --verify --out <existing> to compare a private receipt with its acp-live.json
without starting any executable. This checks consistency, not the author's identity.
"""
import argparse
from contextlib import ExitStack
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import stat
import subprocess
import sys


REPO=Path(__file__).resolve().parents[1]
MOUNTS=("backend/orca/acp_client.py","backend/orca/acp_pipes.py","backend/orca/acp_util.py",
        "backend/stage_e/acp_local_provider.py","backend/stage_e/acp_local_session.py",
        "backend/stage_e/offline_assets.py","backend/stage_e/offline_inference.py",
        "backend/batch2_protocol.py","backend/stage_e/batch2_host.py","docs/batch2/ports.json")


def _sandbox_command():
    """Start each isolated client with the same disposable working directory."""
    from stage_e.acp_local_provider import HOME_MOUNT,WORK
    return ["/usr/bin/bwrap","--die-with-parent","--unshare-all","--new-session","--clearenv",
            "--ro-bind","/usr","/usr","--symlink","usr/lib","/lib","--symlink","usr/lib64","/lib64",
            "--tmpfs","/tmp","--tmpfs",HOME_MOUNT,"--dir",WORK,"--dev","/dev","--proc","/proc",
            "--chdir",WORK,"--setenv","HOME",WORK,"--setenv","PATH","/usr/bin"]


def options(*,crew=False,description=__doc__):
    parser=argparse.ArgumentParser(description=description,allow_abbrev=False)
    action=parser.add_mutually_exclusive_group(required=True)
    if not crew:
        parser.add_argument("--qwen-code",type=Path,help="官方 @qwen-code/qwen-code 0.34.0 原始 tgz，仅在隔离环境解包，不安装")
        parser.add_argument("--node-bin",type=Path,help="本人已信任的 Node.js 22 或更新版本可执行文件，配合 --qwen-code")
        action.add_argument("--check",dest="mode",action="store_const",const="check")
    else:
        parser.add_argument("--group-sequential",action="store_true",help="仅配合 --denied，核对原生单成员顺序群答的零额度拒绝")
    action.add_argument("--denied",dest="mode",action="store_const",const="denied")
    action.add_argument("--enable-local",dest="mode",action="store_const",const="prompt")
    action.add_argument("--verify",dest="mode",action="store_const",const="verify")
    parser.add_argument("--opencode",type=Path,help="已核对的本机 OpenCode 1.19.6 文件，仅复核时可省略")
    parser.add_argument("--engine",type=Path,help="离线 Qwen3-4B-Q4_K_M 目录，仅实际运行时指定")
    parser.add_argument("--question-file",type=Path,help="私有 UTF-8 单行中文问题，限 80 字，不改原文"
                        +("。命令行会给含空格的问题加引号，故不接受空格" if crew else ""))
    parser.add_argument("--out",type=Path,required=True,help="新建私有输出目录，--verify 仅核对已有目录")
    parser.add_argument("--threads",type=int,choices=(1,2,4),default=4)
    parser.add_argument("--seconds",type=int,default=220 if crew else 780,
                        help="本次推理的更短期限，最多 220 秒" if crew else "本次推理的更短期限，最多 780 秒")
    args=parser.parse_args()
    if not crew and (bool(args.qwen_code)!=bool(args.node_bin) or args.qwen_code and (args.opencode or args.mode=="verify")):
        parser.error("Qwen Code 归档与 Node.js 需要成对提供，不能与 --opencode 或 --verify 混用。")
    if crew and args.group_sequential and (args.mode!="denied" or args.engine):
        parser.error("顺序群答只能核对零额度拒绝，不得指定推理引擎。")
    return args


def _file(stack,path,*,question=False):
    from stage_e.acp_local_provider import require
    require(path.is_absolute() and path.resolve(strict=True)==path)
    f=stack.enter_context(os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb"))
    info=os.fstat(f.fileno())
    require(stat.S_ISREG(info.st_mode) and info.st_nlink==1 and info.st_uid==os.getuid()
            and not info.st_mode & (0o7077 if question else 0o7022))
    return f


def _question(stack,path):
    from stage_e.acp_local_provider import require,validate_question
    from stage_e.legacy_source import _sensitive
    f=_file(stack,path,question=True)
    text=validate_question(f.read(257).decode())
    require(not _sensitive(text))
    return text


def _inspect(args):
    from stage_e.acp_local_provider import require
    from stage_e.acp_local_evidence import verify
    from stage_e.legacy_source import _document
    require(not args.opencode and not args.engine)
    with ExitStack() as stack:
        def read(name):
            f=_file(stack,args.out/name,question=True)
            raw=f.read(4*1024*1024+1)
            require(len(raw)<=4*1024*1024)
            return _document(raw),sha256(raw).hexdigest()
        receipt,digest=read("receipt.json")
        export,checksum=read("export/acp-live.json")
        question=_question(stack,args.question_file) if args.question_file else None
        verify(receipt,export,question)
    return dict(consistent=True,receiptSha256=digest,exportSha256=checksum)


def _call(args,*,crew=False):
    from stage_e.acp_local_provider import require,assets
    from stage_e.acp_local_session import PIN
    qwen=not crew and bool(getattr(args,"qwen_code",None))
    require((args.opencode or qwen) and (args.mode=="prompt")==(args.engine is not None)
            and 1<=args.seconds<=(220 if crew else 780))
    root=args.out
    require(root.is_absolute() and root.resolve()==root and root.parent.is_dir()
            and not os.path.lexists(root) and not root.is_relative_to(REPO))
    params=dict(mode=args.mode,hostNet=os.stat("/proc/self/ns/net").st_ino,threads=args.threads,seconds=args.seconds)
    cmd=_sandbox_command()
    with ExitStack() as stack:
        if args.question_file:
            require(args.mode!="check")
            params["question"]=_question(stack,args.question_file)
            if crew:
                from stage_e.crewvela_local import _question as command_question
                command_question(params["question"])
        if qwen:
            from stage_e import acp_qwen
            archive=_file(stack,args.qwen_code)
            require(os.fstat(archive.fileno()).st_size==acp_qwen.SIZE and
                    file_digest(archive,"sha256").hexdigest()==acp_qwen.PIN)
            require(args.node_bin.is_absolute() and args.node_bin.resolve(strict=True)==args.node_bin)
            node=stack.enter_context(os.fdopen(os.open(args.node_bin,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb"))
            snapshot=os.fstat(node.fileno())
            require(stat.S_ISREG(snapshot.st_mode) and snapshot.st_uid in (0,os.getuid())
                    and not snapshot.st_mode & 0o7022 and snapshot.st_mode & 0o111)
            fds=[archive.fileno(),node.fileno()]
            source="backend/stage_e/acp_qwen.py"
            cmd+=["--ro-bind-fd",str(fds[0]),"/qwen-code.tgz","--ro-bind-fd",str(fds[1]),"/bin/node",
                  "--ro-bind",str(REPO/source),"/kit/"+source]
            params["qwen"]=True
        else:
            binary=_file(stack,args.opencode)
            require(os.fstat(binary.fileno()).st_size==215845040 and file_digest(binary,"sha256").hexdigest()==PIN)
            fds=[binary.fileno()]
            cmd+=["--ro-bind-fd",str(fds[0]),"/bin/opencode"]
        for source in MOUNTS:
            cmd+=["--ro-bind",str(REPO/source),"/kit/"+source]
        entry="acp_local_session"
        if crew:
            require(args.mode in ("denied","prompt"))
            if args.group_sequential:
                require(args.mode=="denied" and not args.engine)
                params["group"]=True
            for source in ("backend/crewvela/crewvela_adapter.py","backend/stage_e/crewvela_local.py"):
                cmd+=["--ro-bind",str(REPO/source),"/kit/"+source]
            entry="crewvela_local"
        if args.engine:
            require(args.engine.is_absolute() and args.engine.resolve(strict=True)==args.engine
                    and not root.is_relative_to(args.engine))
            # Validate the entire exact manifest before permitting any directory mount.
            require(assets.verify(args.engine)["fingerprint"]==assets.FINGERPRINT)
            fd=os.open(args.engine,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
            stack.callback(os.close,fd)
            require(os.path.samestat(os.fstat(fd),args.engine.stat()) and
                    assets.verify(args.engine)["fingerprint"]==assets.FINGERPRINT)
            fds.append(fd)
            cmd+=["--ro-bind-fd",str(fd),"/weights"]
        cmd+=["/usr/bin/python3","-IB","-c",
              f"import sys,json;sys.path.insert(0,'/kit/backend');from stage_e.{entry} import run;"
              "print(json.dumps(run(json.load(sys.stdin)),ensure_ascii=False))"]
        root.mkdir(mode=0o700)
        proc=subprocess.run(cmd,cwd="/",env={"PATH":"/usr/bin"},pass_fds=tuple(fds),capture_output=True,
                            input=json.dumps(params).encode(),timeout=300 if crew else (990 if args.mode=="prompt" else 150))
        if proc.returncode or not proc.stdout:
            sys.exit(f"隔离进程未给出回执，退出码 {proc.returncode}。请检查本机沙箱与依赖。")
        return json.loads(proc.stdout)


def _write(path,value):
    raw=value if type(value) is bytes else json.dumps(value,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()
    with path.open("xb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    return sha256(raw).hexdigest()


def main():
    if not sys.flags.isolated or not sys.dont_write_bytecode:
        sys.exit("请用 python3 -IB scripts/zhan_acp_local.py 运行。")
    args=options()
    os.umask(0o077)
    os.environ.clear()
    sys.path.insert(0,str(REPO/"backend"))
    from stage_e.acp_local_provider import WORK
    os.environ.update(PATH="/usr/bin",HOME=WORK)
    try:
        if args.mode=="verify":
            print(json.dumps(_inspect(args)))
            return 0
        from stage_e.acp_local_evidence import verify
        result=_call(args)
        digest=_write(args.out/"receipt.json",result["receipt"])
        public=verify(result["receipt"],result["export"])
        dest=args.out/"export"
        dest.mkdir(mode=0o700)
        export=_write(dest/"acp-live.json",result["export"])
        print(json.dumps(dict(receiptSha256=digest,exportSha256=export,**public),ensure_ascii=False))
        if args.mode=="denied":
            return int(not (not public["ok"] and public["local"]["error"]=="budget_denied"
                            and public["local"]["calls"]==0 and public["local"]["requests"]==1
                            and result["receipt"].get("code")==-32603 and not result["receipt"]["reply"]))
        return int(not public["ok"])
    except (ValueError,KeyError,TypeError,AttributeError,IndexError,RecursionError,OSError,subprocess.TimeoutExpired) as exc:
        sys.exit(f"本机 ACP 已停止（{type(exc).__name__}），请核对输入文件、模型与隔离条件。")


if __name__=="__main__":
    raise SystemExit(main())
