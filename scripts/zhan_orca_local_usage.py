"""Read closed ledgers from zhan_orca_local.py without starting Orca or a model.

python3 -IB scripts/zhan_orca_local_usage.py --ledger /private/run-a/ledger \
    --ledger /private/run-b/ledger --out /private/new-export

Select only cost-live.json in the V9 snapshot picker. Add --verify to check an
existing export against the same ordered inputs. This checks local consistency,
not the identity of a signer or the amount paid to a platform.
"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import sys


ROOT=Path(__file__).resolve().parents[1]


def process(ledgers,out,verify):
    from stage_e.orca_local_goal import _private,_stamp,require
    from stage_e.orca_local_usage import NAME,projection

    require(out.is_absolute() and out==out.resolve() and out.parent.is_dir() and not out.is_relative_to(ROOT))
    require(all(not out.is_relative_to(folder) and not folder.is_relative_to(out) for folder in ledgers))
    if verify:
        _private(out)
    else:
        require(not os.path.lexists(out))
    doc=projection(ledgers)
    path=out/NAME
    raw=json.dumps(doc,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
    if not verify:
        out.mkdir(mode=0o700)
        with path.open("xb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
    stamp=_stamp(path)
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as f:
        require(f.read(len(raw)+1)==raw and _stamp(path)==stamp)
    return dict(verified=True,ledgers=len(ledgers),sha256=sha256(raw).hexdigest(),
                actualPaymentsVerified=False,**doc["tokenAccount"])


def main():
    if not sys.flags.isolated or not sys.flags.dont_write_bytecode:
        sys.exit("请用 python3 -IB scripts/zhan_orca_local_usage.py 运行。")
    parser=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument("--ledger",type=Path,action="append",required=True,help="本人隔离运行的完整本机记录目录，可重复指定")
    parser.add_argument("--out",type=Path,required=True,help="新建的私有输出目录，核对时指定原导出目录")
    parser.add_argument("--verify",action="store_true",help="仅核对现有副本与来源")
    args=parser.parse_args()
    os.umask(0o077)
    os.environ.clear()
    sys.path.insert(0,str(ROOT/"backend"))
    try:
        result=process(args.ledger,args.out,args.verify)
    except (ValueError,KeyError,TypeError,AttributeError,IndexError,RuntimeError,OverflowError,OSError) as exc:
        sys.exit(f"用量核对停止（{type(exc).__name__}）。请检查原始记录完整、调用未重复、目录独用且无链接。")
    print(json.dumps(result,ensure_ascii=False))


if __name__=="__main__":
    main()
