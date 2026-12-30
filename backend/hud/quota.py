#!/usr/bin/env python3
"""工程控制台额度读取（8 家）。

只读额度接口，不发模型消息、不烧额度。
凭证只走 Muse 连接器代理（surrogate），脚本不接触、不解密、不打印、不落盘
任何明文密钥或本机登录态。连接器未注册（用户还没在安全入口填）的厂家返回
ok=false + status="pending_registration"，绝不编数；凭证一填好，重跑本脚本
即自动真读。Qoder 的 PAT 若不能直读额度，脚本尝试用 surrogate 在请求体里
换短期 job token（仅内存使用、用完即弃、不打印不落盘）再读额度；
换不到就如实标 pending 并写明原因。
输出 quota.json（与本脚本同目录）供工程控制台费用页读取。
"""
import datetime
import json
import pathlib
import sys
import tempfile
import urllib.error
import urllib.request
import uuid

import os
import re
import shutil
import subprocess


class DynamicCredentialError(Exception):
    """Keep parser-only use independent of the optional Muse connector."""


def _connector():
    original = sys.path[:]
    try:
        sys.path.insert(0, os.environ.get("CONNECTOR_PROXY_BIN", "/opt/muse/skills/custom-connector-setup/bin"))
        import dynamic_credentials as proxy
        return proxy
    finally:
        sys.path[:] = original


UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/130 Safari/537.36"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):
        raise RuntimeError("redirect refused")


def _open(req):
    try:
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=20) as r:
            return r.status, _connector().read_json_response(r)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")[:300]
    except Exception as e:  # 网络/代理错误，不含密钥
        return None, str(e)[:200]


def get_via_connector(url, connector, hosts, extra_headers=None):
    """经连接器代理 GET。连接器未注册时抛 DynamicCredentialError。"""
    headers = {"Accept": "application/json", "User-Agent": UA}
    if extra_headers:
        headers.update(extra_headers)
    req = urllib.request.Request(url, headers=headers)
    proxy = _connector()
    try:
        proxy.add_surrogate_to_request(req, connector, allowed_hosts=hosts)
    except proxy.DynamicCredentialError as exc:
        raise DynamicCredentialError(str(exc)) from exc
    return _open(req)


def pending(provider, connector, needs, detail=""):
    return {
        "provider": provider,
        "ok": False,
        "status": "pending_registration",
        "connector": connector,
        "needs": needs,
        "detail": detail[:200],
    }


def failed(provider, connector, needs, http_status, detail=""):
    return {
        "provider": provider,
        "ok": False,
        "status": "read_failed",
        "connector": connector,
        "http_status": http_status,
        "needs": needs,
        "detail": str(detail)[:200],
    }


# ---------------- 已真通两家 ----------------

def minimax():
    last = None
    for url in (
        "https://api.minimax.cn/v1/api/openplatform/coding_plan/remains",
        "https://api.minimax.io/v1/api/openplatform/coding_plan/remains",
    ):
        try:
            st, body = get_via_connector(url, "custom.minimax", ["api.minimax.io", "api.minimax.cn"])
        except DynamicCredentialError as e:
            return pending("minimax", "custom.minimax", "连接器 custom.minimax 未注册", str(e))
        if st == 200 and isinstance(body, dict):
            remains = (body.get("data") or body).get("model_remains") or []
            lanes = [
                {
                    "model": m.get("model_name"),
                    "remain_5h_pct": m.get("current_interval_remaining_percent"),
                    "remain_week_pct": m.get("current_weekly_remaining_percent"),
                }
                for m in remains
            ]
            return {"provider": "minimax", "ok": True, "endpoint": url, "lanes": lanes}
        last = failed("minimax", "custom.minimax", "MiniMax 额度接口未返回 200", st, body)
    return last


def glm():
    url = "https://api.z.ai/api/monitor/usage/quota/limit"
    try:
        st, body = get_via_connector(url, "custom.zai-glm", ["api.z.ai", "open.bigmodel.cn"])
    except DynamicCredentialError as e:
        return pending("glm", "custom.zai-glm", "连接器 custom.zai-glm 未注册", str(e))
    if st == 200 and isinstance(body, dict):
        data = body.get("data") or body
        limits = data.get("limits") if isinstance(data, dict) else None
        lanes = []
        for lim in limits or []:
            # percentage 为已用占比（与 remaining 对照实证，quota_evidence
            # 同口径）；补 remain_pct 供 execution_loop 预检读剩余，
            # 只在 percentage 为 0..100 数值时推导，否则 None 不编数。
            used = lim.get("percentage")
            remain = (100 - used if isinstance(used, (int, float))
                      and not isinstance(used, bool) and 0 <= used <= 100
                      else None)
            lanes.append(
                {
                    "type": lim.get("type"),
                    "unit": lim.get("unit"),
                    "number": lim.get("number"),
                    "percentage": used,
                    "remain_pct": remain,
                    "next_reset_time": lim.get("nextResetTime"),
                }
            )
        return {
            "provider": "glm",
            "ok": True,
            "endpoint": url,
            "level": data.get("level") if isinstance(data, dict) else None,
            "lanes": lanes,
            "raw_keys": sorted(data.keys()) if isinstance(data, dict) else [],
        }
    return failed("glm", "custom.zai-glm", "GLM 额度接口未返回 200", st, body)


# ---------------- 待注册五家 ----------------

def _opencode_parse(body):
    usage = body.get("usage") or body
    lanes = []
    for k in ("rolling", "weekly", "monthly"):
        w = usage.get(k) if isinstance(usage, dict) else None
        if isinstance(w, dict):
            lanes.append(
                {"window": k, "used_pct": w.get("percent"), "resets_at": w.get("resetsAt")}
            )
    return lanes


def opencode_go():
    needs = (
        "在安全入口填 OpenCode 个人 API key（opencode.ai 登录后 Account → Personal API keys "
        "创建，或 Go 订阅的同一把 key），注册成 custom.opencode-go 后重跑自动读。"
    )
    last = None
    for url in (
        "https://opencode.ai/zen/go/v1/usage",
        "https://opencode.ai/inference/go/v1/usage",
    ):
        try:
            st, body = get_via_connector(url, "custom.opencode-go", ["opencode.ai"])
        except DynamicCredentialError as e:
            return pending("opencode-go", "custom.opencode-go", needs, str(e))
        if st == 200 and isinstance(body, dict):
            return {"provider": "opencode-go", "ok": True, "endpoint": url,
                    "lanes": _opencode_parse(body)}
        last = failed("opencode-go", "custom.opencode-go",
                      "已注册但额度接口未返回 200（查 key 是否 Go/个人 key、是否被 Cloudflare 拦）",
                      st, body)
    return last


def _qoder_parse(body):
    root = body.get("result") or body.get("data") or body
    if isinstance(root, dict):
        uq = root.get("userQuota") or root.get("user_quota")
        if isinstance(uq, dict):
            return [{
                "window": "credits",
                "total": uq.get("total"),
                "used": uq.get("used"),
                "remaining": uq.get("remaining"),
                "expires_at": root.get("expiresAt") or root.get("expires_at"),
                "user_type": root.get("userType") or root.get("user_type"),
            }]
        usage = root.get("qoderUsage") or root.get("qoder_usage")
        if usage is not None:
            return [{"window": "credits", "raw": usage}]
    return [{"window": "raw", "raw_keys": sorted(body.keys())}]


def _qoder_exchange_and_read(host, connector):
    """PAT 直读失败时：用 surrogate 换短期 job token 再读。job token 只在内存。"""
    entry = _connector().dynamic_credential_entry(connector)
    surrogate = str(entry["surrogate"])
    payload = json.dumps({"personal_token": surrogate}).encode("utf-8")
    req = urllib.request.Request(
        f"https://{host}/api/v1/jobToken/exchange",
        data=payload,
        headers={"Content-Type": "application/json", "Accept": "application/json",
                 "User-Agent": UA},
        method="POST",
    )
    st, body = _open(req)
    if st != 200 or not isinstance(body, dict):
        return None, st  # 不回传 body，避免任何令牌材料进输出
    token = None
    for cand in (body, body.get("data") or {}, body.get("result") or {}):
        if isinstance(cand, dict):
            token = cand.get("token") or cand.get("job_token") or cand.get("jobToken")
            if token:
                break
    if not token:
        return None, st
    req2 = urllib.request.Request(
        f"https://{host}/api/v2/quota/usage",
        headers={"Accept": "application/json", "User-Agent": UA,
                 "Authorization": f"Bearer {token}"},
    )
    st2, body2 = _open(req2)
    del token
    if st2 == 200 and isinstance(body2, dict):
        return body2, st2
    return None, st2


def _qoder(provider, connector, host, console_hint):
    needs = (
        f"在安全入口填 Qoder 个人访问令牌 PAT（pt- 开头，{console_hint}），"
        f"注册成 {connector} 后重跑自动读。两区 PAT 不通用，各填各的。"
    )
    url = f"https://{host}/api/v2/quota/usage"
    try:
        st, body = get_via_connector(url, connector, [host])
    except DynamicCredentialError as e:
        return pending(provider, connector, needs, str(e))
    if st == 200 and isinstance(body, dict):
        return {"provider": provider, "ok": True, "endpoint": url, "method": "pat_direct",
                "lanes": _qoder_parse(body)}
    # PAT 直读不通（额度接口认 job/dt token）：尝试 surrogate 换 token
    try:
        body2, st2 = _qoder_exchange_and_read(host, connector)
    except Exception as e:
        return failed(provider, connector,
                      "PAT 已注册但直读与换 job token 都未通；需确认 PAT 权限/有效期，"
                      "或改走 Qoder 网页用量页人工看", st, str(e))
    if body2 is not None:
        return {"provider": provider, "ok": True, "endpoint": url,
                "method": "pat_exchange_job_token", "lanes": _qoder_parse(body2)}
    return failed(provider, connector,
                  "PAT 已注册但额度接口未通（直读与换 job token 均失败）；"
                  "确认 PAT 是本区签发、未过期，或改走 Qoder 网页用量页人工看",
                  st2, f"direct_http={st}")


def qoder():
    return _qoder("qoder", "custom.qoder", "openapi.qoder.sh",
                  "qoder.com 登录后 Settings → Personal Access Tokens → Create token")


def qoder_cn():
    return _qoder("qoder-cn", "custom.qoder-cn", "openapi.qoder.com.cn",
                  "qoder.com.cn 登录后 设置 → 个人访问令牌 → 创建令牌")


def _zcode_parse(body):
    data = body.get("data") or body
    lanes = []
    for b in (data.get("balances") or []) if isinstance(data, dict) else []:
        lanes.append({
            "window": b.get("name") or b.get("cycle_type"),
            "total": b.get("total_units") or b.get("total_balance") or b.get("total"),
            "used": b.get("used_units") or b.get("used_balance") or b.get("used"),
            "remaining": (b.get("remaining_units") or b.get("available_units")
                          or b.get("remaining_balance")),
            "period_end": (b.get("period_end") or b.get("expires_at")
                           or b.get("next_reset_time")),
        })
    if not lanes and isinstance(data, dict):
        lanes = [{"window": "raw", "raw_keys": sorted(data.keys())}]
    return lanes


def zcode():
    """ZCode 无可复制的长期钥匙（只有登录 JWT），默认不生成安全入口。
    若日后 custom.zcode 被注册（例如官方出了长期 token），本函数自动真读。"""
    needs = (
        "无安全通道：ZCode 只有登录 JWT、没有能复制的长期 API key，"
        "不解密本机登录态就拿不到可填的凭证。同账号 GLM Coding Plan 额度已由 glm 行真读；"
        "ZCode 专属余额只能在 ZCode 客户端/网页人工看，或等官方出长期 token 再注册 custom.zcode。"
    )
    url = "https://zcode.z.ai/api/v1/zcode-plan/billing/balance?app_version=3.17.2"
    try:
        st, body = get_via_connector(
            url, "custom.zcode", ["zcode.z.ai"],
            extra_headers={"x-device-mid": uuid.uuid4().hex},
        )
    except DynamicCredentialError as e:
        return pending("zcode", "custom.zcode", needs, str(e))
    if st == 200 and isinstance(body, dict):
        return {"provider": "zcode", "ok": True, "endpoint": url, "lanes": _zcode_parse(body)}
    return failed("zcode", "custom.zcode",
                  "custom.zcode 已注册但 balance 接口未返回 200（JWT 多半已过期）", st, body)


def _kimi_parse(body):
    usages = body.get("usages") or {}
    lanes = []
    if isinstance(usages, dict):
        for k in ("limit_5h", "limit_7d", "limit_month_total"):
            w = usages.get(k)
            if isinstance(w, dict):
                lanes.append({"window": k, "used_ratio": w.get("used_ratio"),
                              "resets_at": w.get("reset_time")})
    if lanes:
        return lanes
    return [{"window": "raw", "raw_keys": sorted(body.keys())}]


def kimi():
    needs = (
        "若有 Kimi Code 套餐：在安全入口填 Kimi Code API key（kimi.com/code/console 创建，"
        "sk-kimi- 开头），注册成 custom.kimi 后重跑自动读。"
        "若只有 Today 订阅、没有 Kimi Code 套餐，此行可撤（Today 额度不是这个接口，"
        "只能 Today 网页/App 人工看）。"
    )
    url = "https://api.kimi.com/coding/v1/usages"
    try:
        st, body = get_via_connector(url, "custom.kimi", ["api.kimi.com"])
    except DynamicCredentialError as e:
        return pending("kimi", "custom.kimi", needs, str(e))
    if st == 200 and isinstance(body, dict):
        return {"provider": "kimi", "ok": True, "endpoint": url, "lanes": _kimi_parse(body)}
    return failed("kimi", "custom.kimi",
                  "已注册但额度接口未返回 200（确认是 Kimi Code 套餐 key、不是开放平台 key）",
                  st, body)


def _antigravity_parse(text):
    """agy usage TSV -> lanes：组/窗口/剩余%/重置时刻（真读原文解析）。"""
    lanes = []
    for line in str(text or "").splitlines():
        parts = [p.strip() for p in line.split("\t")]
        if len(parts) < 3:
            continue
        m = re.search(r"(\d+(?:\.\d+)?)\s*%", parts[2])
        if not m:
            continue
        lanes.append({
            "model": parts[0], "window": parts[1],
            "remain_pct": float(m.group(1)),
            "resets_at": parts[3] if len(parts) > 3 and parts[3] else None,
        })
    return lanes


def antigravity():
    """反重力 agy 主号额度：跑本机 agy usage（账号订阅登录态归 CLI
    自管，脚本不接触凭据、不发模型消息）。查不到明标不编数。"""
    exe = shutil.which("agy") or str(pathlib.Path.home() / ".local/bin/agy")
    if not pathlib.Path(exe).is_file():
        return {"provider": "antigravity", "ok": False,
                "status": "read_failed",
                "needs": "本机无 agy 命令，反重力额度未验不编数"}
    try:
        r = subprocess.run([exe, "usage"], capture_output=True, text=True,
                           timeout=60)
    except Exception as e:
        return {"provider": "antigravity", "ok": False,
                "status": "read_failed",
                "needs": f"agy usage 执行失败（{type(e).__name__}），额度未验不编数"}
    lanes = _antigravity_parse(r.stdout)
    gemini_week = [ln for ln in lanes
                   if "Gemini" in ln["model"] and "Weekly" in ln["window"]]
    if r.returncode != 0 or not gemini_week:
        return {"provider": "antigravity", "ok": False,
                "status": "read_failed",
                "needs": "agy usage 未返回 Gemini 周额度（查主号登录态），不编数",
                "detail": (r.stderr or r.stdout or "")[:200]}
    return {"provider": "antigravity", "ok": True, "method": "agy usage",
            "lanes": lanes}


def main():
    _connector()  # As before, standalone legacy reads require Muse.
    providers = []
    for name, reader in (("minimax", minimax), ("glm", glm), ("opencode-go", opencode_go),
                         ("qoder-cn", qoder_cn), ("qoder", qoder), ("zcode", zcode),
                         ("kimi", kimi), ("antigravity", antigravity)):
        try:
            provider = reader()
            if not isinstance(provider, dict) or provider.get("provider") != name:
                raise ValueError("invalid provider response")
            json.dumps(provider, allow_nan=False)
        except Exception:
            # A single malformed response must not poison other providers or
            # expose raw credential/proxy exception details.
            provider = {"provider": name, "ok": False, "status": "read_failed",
                        "needs": "额度读取器异常，需要核对接口"}
        providers.append(provider)
    out = {
        "fetched_at": datetime.datetime.now().astimezone().isoformat(),
        "providers": providers,
        "pending": {p["provider"]: p.get("needs", "") for p in providers if not p["ok"]},
    }
    path = pathlib.Path(os.environ.get("QUOTA_SRC", pathlib.Path(__file__).with_name("quota.json")))
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=".quota-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1, allow_nan=False)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
    for p in providers:
        if p["ok"]:
            print(f"{p['provider']}: OK lanes={json.dumps(p.get('lanes'), ensure_ascii=False)[:400]}")
        else:
            print(f"{p['provider']}: {p.get('status')} http={p.get('http_status')} "
                  f"needs={p.get('needs', '')[:120]}")
    print(f"wrote {path}")


if __name__ == "__main__":
    root = pathlib.Path(__file__).resolve().parents[2]
    if (root / "start.py").is_file() and (root / "manifest.json").is_file():
        sys.exit("安装版请在 V9 选择获准的平台，或使用 tools/zhan_quota_snapshot.py。没有发起查询。")
    main()
