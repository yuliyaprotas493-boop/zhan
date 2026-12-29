//! gen-runtime · 调用入口 invoke：请求校验、能力解析与可用性、幂等/回执持久化与状态目录。

use super::*;
use crate::json::{self, Json};
use std::collections::BTreeMap;
use std::fs;
use std::io::{Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

pub fn invoke(registry: &Registry, policy: &Policy, state_dir: &Path, request: &Json) -> InvokeOutcome {
    let invocation_id = request.get("invocationId").and_then(|x| x.as_str()).unwrap_or("").to_string();
    let cap_id = request.get("capabilityId").and_then(|x| x.as_str()).unwrap_or("").to_string();
    let mut rb = ReceiptBuilder::new(&invocation_id, &cap_id);
    if !safe_id(&invocation_id) {
        return rb.finish("invalid", Some("invocationId required: [A-Za-z0-9._-]{1,128}".into()));
    }
    if fs::create_dir_all(state_dir.join("receipts")).is_err() || fs::create_dir_all(state_dir.join("started")).is_err() {
        return rb.finish("failed", Some(format!("cannot create state dir {}", state_dir.display())));
    }
    let (receipt_path, started_path) = state_paths(state_dir, &invocation_id);

    // 幂等：已有回执直接返回；只有 started 没有回执 = 结果未知，绝不重放
    if let Ok(prev) = fs::read_to_string(&receipt_path) {
        if let Ok(mut p) = json::parse(&prev) {
            let st = p.get("status").and_then(|s| s.as_str()).unwrap_or("unknown").to_string();
            p.set("replayed", Json::Bool(true));
            return InvokeOutcome { receipt: p, exit: status_exit(&st) };
        }
    }
    if started_path.exists() {
        rb.j.set("replayed", Json::Bool(false));
        return rb.finish("unknown", Some("previous attempt started without receipt; not re-executed".into()));
    }

    let deny = |rb: ReceiptBuilder, why: String| {
        let o = rb.finish("denied", Some(why));
        let _ = atomic_write(&receipt_path, &o.receipt.to_string_compact());
        o
    };

    let Some(desc) = registry.caps.get(&cap_id) else {
        return deny(rb, format!("unknown capability {cap_id}"));
    };
    rb.j.set("tier", Json::s(desc.tier.name()));

    // ---- 授权：默认拒绝
    let Some(grant) = request.get("grant") else {
        return deny(rb, "grant missing (default deny)".into());
    };
    let caps = grant.str_list("capabilities").unwrap_or_default();
    if !(caps.iter().any(|c| c == &cap_id || c == "*")) {
        return deny(rb, format!("capability {cap_id} not granted"));
    }
    if let Some(tiers) = grant.str_list("tiers") {
        if !tiers.iter().any(|t| t == desc.tier.name()) {
            return deny(rb, format!("tier {} not granted", desc.tier.name()));
        }
    }
    let max_effect = grant.get("maxEffect").and_then(|x| x.as_str()).unwrap_or("read");
    let rank = |e: &str| match e {
        "read" => 0,
        "write" => 1,
        "exec" => 2,
        _ => -1,
    };
    if rank(max_effect) < 0 || rank(&desc.effect) > rank(max_effect) {
        return deny(rb, format!("effect {} exceeds granted maxEffect {max_effect}", desc.effect));
    }
    let allow_network = grant.get("allowNetwork").and_then(|x| x.as_bool()).unwrap_or(false);
    if desc.needs_network && !allow_network {
        return deny(rb, "capability needs network but grant.allowNetwork is false".into());
    }
    let Some(ws) = grant.get("workspace").and_then(|x| x.as_str()) else {
        return deny(rb, "grant.workspace required".into());
    };
    let worktree = match Path::new(ws).canonicalize() {
        Ok(p) if p.is_dir() && p.parent().is_some() => p,
        Ok(_) => return deny(rb, "workspace must be a directory and not /".into()),
        Err(e) => return deny(rb, format!("workspace {ws}: {e}")),
    };
    rb.j.set("workspace", Json::s(worktree.to_string_lossy()));
    let sandbox_mode = grant.get("sandbox").and_then(|x| x.as_str()).unwrap_or("required");
    let engine = sandbox_engine();
    let use_sandbox = match (sandbox_mode, engine) {
        ("required", Some(_)) => true,
        ("required", None) => return deny(rb, "sandbox required but no bwrap engine (fail-closed)".into()),
        ("none", _) => {
            if grant.get("allowUnsandboxed").and_then(|x| x.as_bool()) == Some(true) {
                false
            } else {
                return deny(rb, "sandbox=none requires grant.allowUnsandboxed=true".into());
            }
        }
        (other, _) => return deny(rb, format!("unknown sandbox mode {other}")),
    };

    // ---- 可用性（容器/VM 在这里诚实返回 unavailable）
    let (avail, why) = registry.availability(desc);
    if !avail {
        let o = rb.finish("unavailable", Some(why));
        let _ = atomic_write(&receipt_path, &o.receipt.to_string_compact());
        return o;
    }

    // ---- 熔断
    let breaker_path = state_dir.join("breaker.json");
    let mut breaker = fs::read_to_string(&breaker_path).ok().and_then(|s| json::parse(&s).ok()).unwrap_or_else(Json::obj);
    if let Some(b) = breaker.get(&cap_id) {
        let fails = b.get("failures").and_then(|x| x.as_u64()).unwrap_or(0) as u32;
        let opened = b.get("openedAtMs").and_then(|x| x.as_u64()).unwrap_or(0);
        if fails >= policy.breaker_failures {
            if now_ms().saturating_sub(opened) < policy.breaker_cooldown_ms {
                return rb.finish("circuit_open", Some(format!("{fails} consecutive failures; cooling down")));
            }
        }
    }

    // ---- 资源水位接纳
    let host = host_resources();
    rb.j.set("hostBefore", host.to_json());
    if host.mem_available_kb / 1024 < policy.min_available_mb {
        return rb.finish("resource_rejected", Some(format!("MemAvailable {}MB < watermark {}MB", host.mem_available_kb / 1024, policy.min_available_mb)));
    }
    if let Some(reason) = super::capacity::process_pressure(&host, policy) {
        return rb.finish("resource_rejected", Some(reason));
    }
    let running_dir = state_dir.join("running");
    let _ = fs::create_dir_all(&running_dir);
    // 回收已死的并发标记
    let mut running = 0u64;
    if let Ok(rd) = fs::read_dir(&running_dir) {
        for e in rd.flatten() {
            let alive = fs::read_to_string(e.path()).ok().and_then(|s| s.trim().parse::<u32>().ok()).map(|p| Path::new(&format!("/proc/{p}")).exists()).unwrap_or(false);
            if alive {
                running += 1;
            } else {
                let _ = fs::remove_file(e.path());
            }
        }
    }
    if running >= policy.max_concurrent {
        return rb.finish("resource_rejected", Some(format!("concurrent executions {running} >= limit {}", policy.max_concurrent)));
    }
    let slot = running_dir.join(&invocation_id);
    let _ = fs::write(&slot, unsafe { getpid() }.to_string());

    // started 标记：崩溃后可判定"结果未知"
    let _ = fs::write(&started_path, now_ms().to_string());

    let input = request.get("input").cloned().unwrap_or_else(Json::obj);
    let timeout_ms = request
        .get("limits")
        .and_then(|l| l.get("timeoutMs"))
        .and_then(|x| x.as_u64())
        .map(|t| t.min(desc.timeout_ms))
        .unwrap_or(desc.timeout_ms)
        .max(1);
    let mem_limit_mb = request
        .get("limits")
        .and_then(|l| l.get("memoryMb"))
        .and_then(|x| x.as_u64())
        .map(|m| m.min(desc.memory_limit_mb))
        .unwrap_or(desc.memory_limit_mb);
    rb.j.set("limits", {
        let mut l = Json::obj();
        l.set("timeoutMs", Json::n(timeout_ms as f64));
        l.set("memoryMb", Json::n(mem_limit_mb as f64));
        l
    });

    let ctx = ExecCtx {
        worktree: &worktree,
        input: &input,
        sandbox: use_sandbox,
        allow_network,
        timeout: Duration::from_millis(timeout_ms),
        memory_limit_kb: mem_limit_mb * 1024,
        output_cap: policy.max_output_bytes,
    };
    let started = Instant::now();
    let result = match &desc.binding {
        Binding::Builtin(name) => run_builtin(name, &ctx, &mut rb.timing),
        Binding::Module { interpreter, path } => run_module(interpreter, path, &ctx),
        Binding::Command { argv } => run_command(&cap_id, argv, &ctx),
        Binding::Service { argv, ready_path } => run_service(argv, ready_path, &ctx),
        Binding::Provider { provider } => {
            let p = registry.providers.iter().find(|p| p.name() == provider).unwrap();
            match p.execute(&ProviderRequest { descriptor: desc, input: &input }) {
                Ok(v) => ExecResult::ok_value(v),
                Err(e) => ExecResult::status("unavailable", Some(e)),
            }
        }
    };
    let _ = fs::remove_file(&slot);
    rb.j.set("durationMs", Json::n(started.elapsed().as_millis() as f64));
    rb.j.set("sandbox", Json::s(if matches!(desc.binding, Binding::Builtin(_)) { "in_process_confined" } else if use_sandbox { "bwrap" } else { "unsandboxed_explicit" }));
    rb.j.set("hostAfter", host_resources().to_json());
    for (k, v) in result.fields.clone() {
        rb.j.set(k, v);
    }

    // 熔断计数：超时/内存超限/非零退出计失败；成功清零
    let failed = matches!(result.status.as_str(), "failed" | "timed_out" | "memory_exceeded");
    let mut entry = Json::obj();
    if failed {
        let prev = breaker.get(&cap_id).and_then(|b| b.get("failures")).and_then(|x| x.as_u64()).unwrap_or(0);
        let f = prev + 1;
        entry.set("failures", Json::n(f as f64));
        if f >= policy.breaker_failures as u64 {
            entry.set("openedAtMs", Json::n(now_ms() as f64));
        }
    } else {
        entry.set("failures", Json::n(0.0));
    }
    breaker.set(&cap_id, entry);
    let _ = atomic_write(&breaker_path, &breaker.to_string_compact());

    let o = rb.finish(&result.status, result.reason.clone());
    let _ = atomic_write(&receipt_path, &o.receipt.to_string_compact());
    let _ = fs::remove_file(&started_path);
    o
}

