"""Explicit one-shot legacy quota import. No scheduled work or login flow."""
import argparse
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from decimal import Decimal
import importlib.util
import json
import os
from pathlib import Path
import re
import sys

_PROXY = "/opt/muse/skills/custom-connector-setup/bin"
_READERS = {"minimax":"minimax", "glm":"glm", "opencode-go":"opencode_go",
            "qoder":"qoder", "qoder-cn":"qoder_cn", "kimi":"kimi", "zcode":"zcode"}
_STATUS = {"pending_registration":"连接器提示此来源尚未登记",
           "unavailable":"本机 Muse 连接器或读取组件不可用",
           "read_failed":"读取失败或数据无法核对，未重试",
           "skipped":"已跳过，此来源需要运行外部程序",
           "ok":"已读取额度"}


def _reader():
    # The historical module imports its connector at module load. Never search
    # for a substitute in the work directory or a user-supplied module path.
    if (os.environ.get("CONNECTOR_PROXY_BIN", _PROXY) != _PROXY or
            not (Path(_PROXY)/"dynamic_credentials.py").is_file() or
            "dynamic_credentials" in sys.modules):
        return None
    path = Path(__file__).resolve().parents[1]/"backend/hud/quota.py"
    spec = importlib.util.spec_from_file_location("_zhan_quota_reader", path)
    module = importlib.util.module_from_spec(spec)
    original = sys.path[:]
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path[:] = original
    return module


def _number(n, limit=2**53-1):
    if type(n) not in (int,float) or not 0<=n<=limit:
        raise ValueError
    return n


def _checked(obj):
    # Check both the response envelope and the payload actually used by the
    # legacy parser. An HTTP success alone does not establish usable numbers.
    if not isinstance(obj,dict) or obj.get("error") or obj.get("errors"):
        raise ValueError
    for key in ("ok","success","isSuccess","is_success"):
        if key in obj and obj[key] is not True:
            raise ValueError
    for key in ("code","status","status_code","statusCode","error_code","errorCode","errcode"):
        if key in obj:
            value = obj[key]
            allowed = ("0",) if key.startswith("err") else ("0","200","ok","success")
            if type(value) not in (int,str) or str(value).lower() not in allowed:
                raise ValueError
    if "base_resp" in obj:
        base = _checked(obj["base_resp"])
        if str(base.get("status_code"))!="0":
            raise ValueError
    return obj


def _alias(row, *keys):
    values = [row[k] for k in keys if row.get(k) is not None]
    if not values:
        return None
    if len(values)>1 and len({json.dumps(v,sort_keys=True,allow_nan=False) for v in values})!=1:
        raise ValueError
    return values[0]


def _payload(provider, body):
    _checked(body)
    if provider in ("qoder","qoder-cn"):
        root = _alias(body,"result","data")
        root = body if root is None else _checked(root)
        return {"userQuota":_checked(_alias(root,"userQuota","user_quota")),
                "expires_at":_alias(root,"expiresAt","expires_at")}
    if provider in ("opencode-go","kimi"):
        key = "usage" if provider=="opencode-go" else "usages"
        windows = ("rolling","weekly","monthly") if provider=="opencode-go" else ("limit_5h","limit_7d","limit_month_total")
        root = _checked(body.get(key,body if provider=="opencode-go" else None))
        return {key:{name:_checked(root[name]) for name in windows if name in root}}
    root = _checked(body.get("data",body))
    key = {"minimax":"model_remains","glm":"limits","zcode":"balances"}[provider]
    items = root.get(key)
    if not isinstance(items,list) or not 1<=len(items)<=16:
        raise ValueError
    rows = [_checked(item) for item in items]
    if provider=="zcode":
        # Supply the last alias consumed by each legacy 'or' chain. Zero is
        # a reading, not a signal to select a different balance.
        rows = [dict(total=_alias(r,"total_units","total_balance","total"),
                     used=_alias(r,"used_units","used_balance","used"),
                     remaining_balance=_alias(r,"remaining_units","available_units","remaining_balance"),
                     next_reset_time=_alias(r,"period_end","expires_at","next_reset_time")) for r in rows]
    return {key:rows}


def _lane(provider, src):
    # Never copy arbitrary metadata, even from HTTP 200 responses.
    out = {}
    reset = None
    if provider=="minimax":
        for key in ("remain_5h_pct","remain_week_pct"):
            if src.get(key) is not None:
                out[key] = _number(src[key],100)
        model = src.get("model")
        if out and isinstance(model,str) and re.fullmatch(r"MiniMax-M[0-9]{1,2}(?:\.[0-9]{1,2})?(?:-highspeed)?",model):
            out["model"] = model
    elif provider=="glm":
        out["percentage"] = _number(src.get("percentage"),100)
        if type(src.get("unit")) is int:
            out["unit"] = _number(src["unit"],100)
        reset = "next_reset_time"
    elif provider in ("opencode-go","kimi"):
        key, limit, windows = (("used_pct",100,("rolling","weekly","monthly")) if provider=="opencode-go"
                               else ("used_ratio",1,("limit_5h","limit_7d","limit_month_total")))
        if src.get("window") not in windows:
            raise ValueError
        out = {"window":src["window"],key:_number(src.get(key),limit)}
        reset = "resets_at"
    else:
        for key in ("total","remaining","used"):
            if src.get(key) is not None:
                out[key] = _number(src[key])
        if "total" in out and (any(v>out["total"] for v in out.values()) or
                len(out)==3 and Decimal(str(out["remaining"]))+Decimal(str(out["used"]))!=Decimal(str(out["total"]))):
            raise ValueError
        if out and provider in ("qoder","qoder-cn"):
            out["window"] = "credits"
        reset = "period_end" if provider=="zcode" else "expires_at"
    if not out:
        raise ValueError
    if reset and src.get(reset) is not None:
        try:
            parsed = datetime.fromisoformat(src[reset])
            out[reset] = parsed.astimezone(timezone.utc).isoformat() if parsed.tzinfo else "unknown"
        except (TypeError,ValueError,OverflowError):
            out[reset] = "unknown"
    return out


def _one(module, provider):
    if provider not in _READERS:
        return "skipped", []
    if module is None:
        return "unavailable", []
    original = module.get_via_connector
    attempted = False

    def once(*args, **kwargs):
        nonlocal attempted
        if attempted:
            raise ValueError
        attempted = True
        status, body = original(*args, **kwargs)
        # Stop *before* the old code can try another URL or exchange a token.
        if status!=200:
            raise ValueError
        return status, _payload(provider,body)

    module.get_via_connector = once
    try:
        row = getattr(module,_READERS[provider])()
        if row.get("status")=="pending_registration":
            return "pending_registration", []
        lanes = row.get("lanes")
        if (not attempted or row.get("provider")!=provider or row.get("ok") is not True or
                not isinstance(lanes,list) or not 1<=len(lanes)<=16):
            raise ValueError
        return "ok", [_lane(provider,lane) for lane in lanes]
    except (ImportError,FileNotFoundError):
        return "unavailable", []
    except (Exception,SystemExit):
        return "read_failed", []
    finally:
        module.get_via_connector = original


def _snapshot(providers):
    at = datetime.now(timezone.utc).isoformat()
    rows, pending = [], {}
    with open(os.devnull,"w") as sink, redirect_stdout(sink), redirect_stderr(sink):
        try:
            module = _reader() if any(p in _READERS for p in providers) else None
        except (Exception,SystemExit):
            module = None
        for provider in providers:
            status, lanes = _one(module,provider)
            rows.append(dict(provider=provider,ok=status=="ok",status=status,lanes=lanes))
            if status!="ok":
                pending[provider] = _STATUS[status]
    return dict(fetched_at=at,providers=rows,pending=pending)


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError  # argparse normally echoes the rejected input


def main(argv=None):
    parser = _Parser(prog="zhan_quota_snapshot.py",allow_abbrev=False,
                     description="默认离线。仅用已有系统 Muse 连接器，每个指定来源最多一次只读 GET，不登录、不换取令牌。")
    parser.add_argument("--read-once",action="store_true",help="明确请求本次读取，任何失败都不自动重试")
    parser.add_argument("--provider",action="append",choices=[*_READERS,"antigravity"],help="可重复指定不同来源。antigravity 需要外部程序，将跳过")
    parser.add_argument("--output",action="append",help="新目录中的 quota-live.json，上级须已存在")
    args = sys.argv[1:] if argv is None else argv
    if not args:
        parser.print_help()
        return 0
    try:
        opt = parser.parse_args(args)
        if (not opt.read_once or not opt.provider or len(set(opt.provider))!=len(opt.provider)
                or len(opt.output or [])!=1):
            raise ValueError
        path = Path(opt.output[0]).absolute()
        if path.name!="quota-live.json" or path.parent.parent.resolve(strict=True)!=path.parent.parent:
            raise ValueError
        path.parent.mkdir(mode=0o700)
        fd = os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
    except (OSError,ValueError,RuntimeError):
        print("未读取。请明确指定 --read-once、不同的 --provider 和 --output 新目录/quota-live.json。",file=sys.stderr)
        return 2
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as out:
            doc = _snapshot(opt.provider)
            json.dump(doc,out,ensure_ascii=False,allow_nan=False)
            out.write("\n")
    except (Exception,SystemExit):
        print("无法完成快照，请勿使用本次文件。",file=sys.stderr)
        return 2
    for item in doc["providers"]:
        print(item["provider"],_STATUS[item["status"]])
    return 1 if doc["pending"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
