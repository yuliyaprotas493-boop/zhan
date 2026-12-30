"""Pack or verify signed change records offline. Never searches projects, runs code or contacts a model."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import stat
import sys
from zipfile import BadZipFile, ZipFile, ZipInfo, ZIP_STORED

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"backend"))
from batch2_protocol import Refusal
from stage_e.change_proof import check_trial_evidence, unique_fields, verify

_MIB = 1024*1024
_LIMITS = {"trial.json":16*_MIB,"trial.decision":8192,"evidence.json":32*_MIB,"changes.zip":10*_MIB}
_TOTAL = 64*_MIB


def _check(ok):
    if not ok:
        raise ValueError("材料路径、长度或包结构不合要求。")


def _identity(pairs):
    trusted = dict(pairs)
    _check(len(trusted)==len(pairs))
    return trusted


def _limit(name):
    if name in _LIMITS:
        return _LIMITS[name]
    _check(re.fullmatch(r"review/[0-9a-f]{64}\.(json|sig)",name))
    return 64 if name.endswith(".sig") else 128*1024


def _read(path, limit):
    fd = os.open(path,os.O_RDONLY | os.O_NONBLOCK | getattr(os,"O_NOFOLLOW",0))
    with os.fdopen(fd,"rb") as file:
        info = os.fstat(fd)
        _check(stat.S_ISREG(info.st_mode) and 0<info.st_size<=limit)
        data = file.read(limit+1)
        _check(len(data)==info.st_size)
        return data


def _load(path):
    records = {}
    with ZipFile(BytesIO(_read(path,_TOTAL))) as package:
        _check(not package.comment and 6<=len(package.infolist())<=22)
        for item in package.infolist():
            name = item.filename
            _check(item.orig_filename==name and name not in records and item.compress_type==ZIP_STORED
                   and item.flag_bits==0 and not item.extra and not item.comment and item.external_attr==0o100600<<16
                   and 0<item.file_size==item.compress_size<=_limit(name))
            records[name] = package.read(item)
    return records


def _pack(args, trusted):
    # The author, reviewer and owner supply the exact already-exported bytes.
    # No recursive workspace copy, no fallback signer and no embedded trust root.
    paths = {"trial.json":args.trial,"trial.decision":args.trial.with_suffix(".decision"),
             "evidence.json":args.evidence,"changes.zip":args.changes}
    _check(1<=len(args.checks)<=9)
    for request in args.checks:
        name = "review/"+request.name
        _check(name not in paths and name.endswith(".json"))
        paths[name] = request
        paths[name[:-5]+".sig"] = request.with_suffix(".sig")
    records = {name:_read(path,_limit(name)) for name,path in paths.items()}
    _check(sha256(records["trial.json"]).hexdigest()==args.trial.stem)
    result = verify(records,trusted)
    payload = BytesIO()
    with ZipFile(payload,"w",compression=ZIP_STORED) as package:
        for name in sorted(records):
            item = ZipInfo(name)
            item.create_system = 3
            item.external_attr = 0o100600<<16
            package.writestr(item,records[name])
    _check(payload.tell()<=_TOTAL)
    with args.output.open("xb") as file:
        file.write(payload.getvalue())
    return result


def _preflight(args, trusted):
    request = _read(args.trial,_limit("trial.json"))
    proof = _read(args.evidence,_limit("evidence.json"))
    parsed = json.loads(proof.decode(), object_pairs_hook=unique_fields)
    _check(type(parsed) is dict and args.trial.stem == sha256(request).hexdigest())
    fields = dict(request=args.trial.stem, decision=parsed.get("decision"), reason=parsed.get("reason"),
                  evidence=sha256(proof).hexdigest())
    check_trial_evidence(request,fields,proof,trusted)
    print("材料格式与请求相符。未验签，未批准，未写入。")
    print("请求 SHA-256",fields["request"])
    print("证据 SHA-256",fields["evidence"])


def main():
    parser = argparse.ArgumentParser(description="离线核对交付副本与独审签名。公钥须从独立可信渠道另行取得。")
    parser.add_argument("--trusted",type=Path,required=True,help="事先指定的独审方公开身份 JSON")
    actions = parser.add_subparsers(dest="action",required=True)
    preflight = actions.add_parser("preflight",help="签署前只读检查功能验证材料，不生成签名或决定")
    preflight.add_argument("--trial",type=Path,required=True)
    preflight.add_argument("--evidence",type=Path,required=True)
    review = actions.add_parser("verify",help="从签名材料包重新计算，不解压执行")
    review.add_argument("bundle",type=Path)
    create = actions.add_parser("pack",help="仅从指定的已签署记录和交付包创建离线材料")
    create.add_argument("--trial",type=Path,required=True,help="原始 <sha>.json，同目录应有 .decision")
    create.add_argument("--checks",type=Path,nargs="+",required=True,help="所有已核验的检查 JSON，各有同名 .sig")
    create.add_argument("--evidence",type=Path,required=True)
    create.add_argument("--changes",type=Path,required=True)
    create.add_argument("--output",type=Path,required=True,help="安装包外全新材料包的路径")
    args = parser.parse_args()
    try:
        if args.action=="pack" and (ROOT/"manifest.json").is_file() and args.output.resolve().is_relative_to(ROOT):
            parser.exit(1,"请将 --output 指向安装包外的新文件。\n")
        trusted = json.loads(_read(args.trusted,4096), object_pairs_hook=_identity)
        if args.action=="preflight":
            _preflight(args,trusted)
            return
        result = verify(_load(args.bundle),trusted) if args.action=="verify" else _pack(args,trusted)
        print(json.dumps(result,ensure_ascii=False,indent=2))
        print("已核对离线记录和交付字节。当前权限、实时账本与本人签收仍须在原工作台核实。")
    except ModuleNotFoundError as exc:
        if exc.name == "cryptography":
            parser.exit(1,"离线验签需要已有 cryptography 的 Python 环境。\n")
        raise
    except (Refusal,ValueError,BadZipFile,OSError,KeyError,TypeError,AttributeError,OverflowError,RecursionError,RuntimeError):
        parser.exit(1,"未能核对这份材料。请检查是否齐全、独审身份是否匹配及新包路径是否可用。\n")


if __name__=="__main__":
    os.umask(0o077)
    main()
