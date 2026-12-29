//! gen-runtime · 执行策略与隔离：Policy、bwrap 沙箱前缀与环境清洗、回执落盘助手、工作树路径约束（防越界读写）。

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

// --------------------------------------------------------------- policy

#[derive(Debug, Clone)]
pub struct Policy {
    /// 面向 8GB 单机：低于该可用内存水位拒绝接纳新执行
    pub min_available_mb: u64,
    pub max_host_processes: u64,
    /// Preserve an operator's explicit ceiling on all process entries, including zombies.
    pub strict_process_count: bool,
    /// 同一状态目录下允许的并发执行数
    pub max_concurrent: u64,
    pub max_output_bytes: usize,
    pub breaker_failures: u32,
    pub breaker_cooldown_ms: u64,
}

impl Default for Policy {
    fn default() -> Self {
        Policy {
            min_available_mb: 768,
            max_host_processes: 4096,
            strict_process_count: false,
            max_concurrent: 4,
            max_output_bytes: 256 * 1024,
            breaker_failures: 3,
            breaker_cooldown_ms: 30_000,
        }
    }
}

pub fn sandbox_engine() -> Option<&'static str> {
    if cfg!(target_os = "linux") && which("bwrap").is_some() {
        Some("bwrap")
    } else {
        None
    }
}

pub(crate) const SYSTEM_RO: [&str; 7] = ["/usr", "/lib", "/lib64", "/bin", "/sbin", "/etc/ssl", "/etc/ca-certificates"];

pub(crate) fn bwrap_prefix(worktree: &Path, allow_network: bool) -> Vec<String> {
    let wt = worktree.to_string_lossy().to_string();
    let mut a: Vec<String> = vec!["bwrap".into(), "--die-with-parent".into(), "--new-session".into()];
    for p in SYSTEM_RO {
        a.push("--ro-bind-try".into());
        a.push(p.into());
        a.push(p.into());
    }
    for x in ["--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp"] {
        a.push(x.into());
    }
    a.extend(["--bind".into(), wt.clone(), wt.clone(), "--chdir".into(), wt]);
    for x in ["--unshare-pid", "--unshare-ipc", "--unshare-uts", "--unshare-cgroup-try"] {
        a.push(x.into());
    }
    if !allow_network {
        a.push("--unshare-net".into());
    }
    a.push("--".into());
    a
}

pub(crate) fn scrubbed_env(worktree: &Path) -> Vec<(String, String)> {
    let mut env = Vec::new();
    for k in ["PATH", "LANG", "LC_ALL", "TERM"] {
        if let Ok(v) = std::env::var(k) {
            env.push((k.to_string(), v));
        }
    }
    env.push(("HOME".into(), worktree.to_string_lossy().into()));
    env.push(("TMPDIR".into(), "/tmp".into()));
    env.push(("PYTHONDONTWRITEBYTECODE".into(), "1".into()));
    env
}

// -------------------------------------------------------------- receipts

pub(crate) fn now_ms() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_millis() as u64).unwrap_or(0)
}

pub(crate) fn safe_id(id: &str) -> bool {
    !id.is_empty() && id.len() <= 128 && id.chars().all(|c| c.is_ascii_alphanumeric() || "._-".contains(c))
}

pub(crate) fn atomic_write(path: &Path, data: &str) -> std::io::Result<()> {
    let tmp = path.with_extension(format!("tmp{}", unsafe { getpid() }));
    fs::write(&tmp, data)?;
    fs::rename(&tmp, path)
}

// ------------------------------------------------------------ path guard

pub(crate) fn confine(worktree: &Path, rel: &str) -> Result<PathBuf, String> {
    if rel.contains('\0') {
        return Err("path contains NUL".into());
    }
    let p = Path::new(rel);
    if p.is_absolute() {
        return Err(format!("absolute path not allowed: {rel}"));
    }
    if p.components().any(|c| matches!(c, std::path::Component::ParentDir)) {
        return Err(format!("parent traversal not allowed: {rel}"));
    }
    let joined = worktree.join(p);
    // 解析已存在部分的符号链接，防止经符号链接逃逸
    let mut probe = joined.clone();
    let mut tail = Vec::new();
    while !probe.exists() {
        if let Some(name) = probe.file_name() {
            tail.push(name.to_owned());
        }
        match probe.parent() {
            Some(par) => probe = par.to_path_buf(),
            None => break,
        }
    }
    let real = probe.canonicalize().map_err(|e| format!("resolve {rel}: {e}"))?;
    if !real.starts_with(worktree) {
        return Err(format!("path escapes workspace: {rel}"));
    }
    let mut full = real;
    for t in tail.iter().rev() {
        full.push(t);
    }
    Ok(full)
}

pub(crate) fn check_arg_paths(worktree: &Path, args: &[String]) -> Result<(), String> {
    for a in args {
        let candidate = a.split_once('=').map(|(_, v)| v).unwrap_or(a);
        if candidate.split('/').any(|seg| seg == "..") {
            return Err(format!("argument escapes workspace via '..': {a}"));
        }
        if candidate.starts_with('/') {
            let real = Path::new(candidate).canonicalize().unwrap_or_else(|_| PathBuf::from(candidate));
            let allowed = real.starts_with(worktree)
                || SYSTEM_RO.iter().any(|s| real.starts_with(s))
                || real.starts_with("/tmp")
                || real.starts_with("/dev");
            if !allowed {
                return Err(format!("absolute argument outside workspace: {a}"));
            }
        }
    }
    Ok(())
}

