"""Run by an appointed independent operator, never launched by the workbench.

An operator selects one exact operation, a separately inspected set of originals,
a new rehearsal path, a short validity window and their own record directory.
The workbench receives a public identity only. There is no general signing API.
"""
import argparse
from contextlib import contextmanager, ExitStack
import fcntl
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import time

sys.dont_write_bytecode = True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    from verification.review_live import live_packet
    from verification.review_mandate import FAMILY, OBJECTIVES, appointment, payload, reference, select
    from verification.review_sources import Mismatch, checksum, digest, directory, parse, read, require
    from verification.review_packet import pretty
except ModuleNotFoundError as exc:
    if exc.name == "cryptography":
        raise SystemExit("独审端需要安装了 cryptography 的 Python。") from None
    raise


def publish(path, data):
    """No replacement, including after a concurrent handoff."""
    directory(path.parent,private=True)
    with tempfile.NamedTemporaryFile(dir=path.parent) as tmp:
        tmp.write(data)
        tmp.flush()
        os.fsync(tmp.fileno())
        os.link(tmp.name,path)
    fd = os.open(path.parent,os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


@contextmanager
def locked_order(work):
    # Keep the application from advancing until the entire verified wave is published.
    with ExitStack() as stack:
        def hold(path, folder):
            directory(path.parent)
            mode = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
            fd = os.open(path,mode | (os.O_DIRECTORY if folder else 0))
            stack.callback(os.close,fd)
            info = os.fstat(fd)
            require(folder or stat.S_ISREG(info.st_mode) and info.st_nlink==1)
            fcntl.flock(fd,fcntl.LOCK_SH | fcntl.LOCK_NB)
            require(os.path.samestat(path.lstat(),info))
        hold(work/"private/orders",True)
        goals = list(directory(work/"goals").glob("g-*"))
        require(len(goals)==1 and re.fullmatch("g-[0-9a-f]{10}",goals[0].name),"只允许单个目标")
        hold(goals[0]/".command.lock",False)
        yield goals[0]


class Review:
    def __init__(self, args):
        self.data, self.out = args.data.absolute(),args.output.absolute()
        root=Path(__file__).resolve().parents[1]
        if (root/"start.py").is_file() and (root/"manifest.json").is_file() and any(
            folder.resolve().is_relative_to(root) for folder in (self.data,self.out)):
            raise SystemExit("工作区和独审记录请放在安装包外的私有目录。")
        self.work = self.data/"work"
        self.inbox = self.work/"private/review-requests"
        sources = directory(args.originals)
        for folder in (self.data,self.out):
            directory(folder.parent)
            require(folder.resolve()==folder and not os.path.lexists(folder) and not folder.is_relative_to(sources),
                    "工作区和独审记录均须新建，且不能放入原件目录")
        require(not self.data.is_relative_to(self.out) and not self.out.is_relative_to(self.data),
                "独审记录须独立保存")
        require(re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_.-]{2,63}",args.member), "请指定独立审查员的成员编号")
        require(1<=args.minutes<=60,"独审时限为 1 到 60 分钟")
        originals = reference(sources)
        self.key = Ed25519PrivateKey.generate()
        public = self.key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)
        self.person = dict(member=args.member, instance="review-"+checksum(public)[:32],
                           family=FAMILY+"."+args.allow,public_key=public.hex())
        self.until = time.monotonic()+args.minutes*60
        self.permit = appointment(self.data,originals,self.person,args.allow,int(time.time())+args.minutes*60)
        self.binding = None
        self.issued = set()
        self.out.mkdir(0o700)
        publish(self.out/"appointment.json",pretty(self.permit))
        publish(self.out/"reviewer.json",pretty(self.person))

    def active(self):
        if (time.monotonic() >= self.until or time.time()>=self.permit["expires"]
                or os.path.lexists(self.out/"STOP") or os.path.lexists(self.work/"REVOKED")):
            raise SystemExit("独审授权已停止或到期。已签原件保留，未替用户签收。")
        require(directory(self.out,private=True)==self.out and parse(read(self.out/"appointment.json",128*1024))==self.permit
                and parse(read(self.out/"reviewer.json",4096))==self.person,"独审授权或身份变动")

    def wave(self):
        directory(self.data,private=True)
        with locked_order(self.work) as folder:
            meta = parse(read(folder/"meta.json",32*1024*1024))
            if meta.get("paused") or meta.get("status")!="awaiting_review":
                return False
            self.active()
            packet = live_packet(self.work,self.data/"samples",self.data/"organization")
            binding, refs, final = select(packet,self.permit,self.binding)
            require(folder.name==binding["goal"] and digest(str(self.data))==self.permit["project"])
            self.binding = binding
            if not refs:
                return False
            require(not self.issued.intersection(refs),"已签原件丢失，须独立核对")
            require(len(self.issued)+len(refs) <= 2*len(self.permit["originals"])+1,"超出独审次数")
            messages = {rid:payload(self.inbox,rid,self.permit,binding) for rid in refs}
            # Persist the independent evidence before releasing any detached signature.
            batch = dict(binding=binding, requested=refs, verified=packet, checkedAt=int(time.time()))
            publish(self.out/(digest(refs)+".json"),pretty(batch))
            for rid,raw in messages.items():
                self.active()
                require(payload(self.inbox,rid,self.permit,binding)==raw
                        and not os.path.lexists(self.inbox/(rid+".return.sig")))
                signature = self.key.sign(raw)
                self.key.public_key().verify(signature,raw)
                publish(self.out/(rid+".sig"),signature)
                self.active()
                publish(self.inbox/(rid+".sig"),signature)
                self.issued.add(rid)
            print(f"独立复算并签署 {len(refs)} 份，累计 {len(self.issued)} 份。",flush=True)
            return final

    def serve(self):
        scope = "整批只读查重，接受限定的自然问法" if "wording" in self.permit else f"精确目标「{self.permit['objective']}」"
        print(f"仅限本机演练，{scope}，原件 {len(self.permit['originals'])} 份。",
              "仅将 reviewer.json 的公开身份交给工作台。",flush=True)
        last = ""
        while True:
            self.active()
            try:
                if self.inbox.is_dir() and self.wave():
                    print("本次独审已结束。交付由工作台另行核实，签收由用户决定。",flush=True)
                    return
            except (FileNotFoundError,BlockingIOError):
                pass  # Host is publishing or advancing. Recheck from originals on the next pass.
            except Mismatch as exc:
                label = str(exc)
                if last != label:
                    print("本轮暂未签署，"+label+"。",file=sys.stderr,flush=True)
                last = label
            time.sleep(0.5)


def main():
    parser = argparse.ArgumentParser(description="独立审查端。仅限获任命的独立审查员在单独进程中使用。")
    parser.add_argument("--allow",choices=tuple(OBJECTIVES),required=True,
                        help="只授权一张本机演练订单。questions 接受整批只读查重的限定问法，其他选项均要求目标原话完全一致。")
    parser.add_argument("--member",required=True,help="本人获任命的独立成员编号")
    parser.add_argument("--originals",type=Path,required=True,help="独审员已逐项确认的非敏感参考目录")
    parser.add_argument("--data",type=Path,required=True,help="工作台将使用的全新演练目录")
    parser.add_argument("--output",type=Path,required=True,help="全新、独立的本人私有记录目录")
    parser.add_argument("--minutes",type=int,default=15,help="有效分钟数，1 至 60")
    args=parser.parse_args()
    try:
        Review(args).serve()
    except KeyboardInterrupt:
        parser.exit(130,"独审员停止了本次复算。\n")
    except (ValueError, OSError, TypeError, KeyError, IndexError, AttributeError, OverflowError, RecursionError):
        parser.exit(1,"独审无法继续。请检查授权、原件、实际记录和独审环境，保留现有证据。\n")


if __name__=="__main__":
    os.umask(0o077)
    main()
