//! gen-runtime · 受监控进程执行与调用回执：输出截断收集、超时/内存监控启动、服务输出汇、InvokeOutcome 与回执构造。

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

#[cfg(target_os = "linux")]
mod peak;

// ------------------------------------------------------------- execution

#[derive(Default, Debug)]
pub(crate) struct ProcOutcome {
    pub(crate) exit_code: Option<i32>,
    pub(crate) signal: Option<i32>,
    pub(crate) stdout: Vec<u8>,
    pub(crate) stderr: Vec<u8>,
    pub(crate) stdout_truncated: bool,
    pub(crate) stderr_truncated: bool,
    pub(crate) peak_rss_kb: u64,
    pub(crate) timed_out: bool,
    pub(crate) memory_exceeded: bool,
    pub(crate) duration_ms: u64,
    pub(crate) pid: u32,
}

pub(crate) fn drain(mut pipe: impl Read + Send + 'static, cap: usize, sink: Arc<Mutex<(Vec<u8>, bool)>>) -> std::thread::JoinHandle<()> {
    std::thread::spawn(move || {
        let mut buf = [0u8; 8192];
        loop {
            match pipe.read(&mut buf) {
                Ok(0) | Err(_) => break,
                Ok(n) => {
                    let mut g = sink.lock().unwrap();
                    let room = cap.saturating_sub(g.0.len());
                    let take = room.min(n);
                    g.0.extend_from_slice(&buf[..take]);
                    if take < n {
                        g.1 = true;
                    }
                }
            }
        }
    })
}

pub(crate) fn spawn_monitored(
    argv: &[String],
    worktree: &Path,
    sandbox: bool,
    allow_network: bool,
    stdin_data: Option<&[u8]>,
    timeout: Duration,
    memory_limit_kb: u64,
    output_cap: usize,
    ready: Option<&dyn Fn(&ProcHandle) -> bool>,
) -> Result<(ProcOutcome, Option<std::process::Child>, bool), String> {
    let mut full: Vec<String> = if sandbox {
        let mut p = bwrap_prefix(worktree, allow_network);
        p.extend(argv.iter().cloned());
        p
    } else {
        argv.to_vec()
    };
    let prog = full.remove(0);
    let mut cmd = Command::new(&prog);
    cmd.args(&full)
        .current_dir(worktree)
        .env_clear()
        .envs(scrubbed_env(worktree))
        .stdin(if stdin_data.is_some() { Stdio::piped() } else { Stdio::null() })
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        cmd.process_group(0);
    }
    let start = Instant::now();
    let mut child = cmd.spawn().map_err(|e| format!("spawn {prog}: {e}"))?;
    let pid = child.id();
    #[cfg(target_os = "linux")]
    let startup = (sandbox && ready.is_none()).then(|| peak::watch(pid));
    if let Some(data) = stdin_data {
        if let Some(mut si) = child.stdin.take() {
            let d = data.to_vec();
            std::thread::spawn(move || {
                let _ = si.write_all(&d);
            });
        }
    }
    let out_sink = Arc::new(Mutex::new((Vec::new(), false)));
    let err_sink = Arc::new(Mutex::new((Vec::new(), false)));
    let t_out = drain(child.stdout.take().unwrap(), output_cap, out_sink.clone());
    let t_err = drain(child.stderr.take().unwrap(), output_cap, err_sink.clone());

    let mut peak = 0u64;
    let mut timed_out = false;
    let mut mem_exceeded = false;
    let ready_ok = ready.is_none();
    let status;
    loop {
        let rss = tree_rss_kb(pid);
        if rss > peak {
            peak = rss;
        }
        if let Some(cb) = ready {
            if !ready_ok && cb(&ProcHandle { pid }) {
                // 服务：就绪后交还 child 给调用方继续请求
                let o = ProcOutcome { peak_rss_kb: peak, pid, duration_ms: start.elapsed().as_millis() as u64, ..Default::default() };
                // 输出线程继续在后台收集
                std::mem::forget(t_out);
                std::mem::forget(t_err);
                SERVICE_SINKS.lock().unwrap().insert(pid, (out_sink.clone(), err_sink.clone()));
                return Ok((o, Some(child), true));
            }
        }
        // Read only while this PID is still ours, before the only reaping wait.
        #[cfg(target_os = "linux")]
        if let Some(mark) = &startup {
            peak = peak.max(mark.load(std::sync::atomic::Ordering::Relaxed));
        }
        match child.try_wait() {
            Ok(Some(s)) => {
                status = Some(s);
                break;
            }
            Ok(None) => {}
            Err(e) => return Err(format!("wait: {e}")),
        }
        if start.elapsed() > timeout {
            timed_out = true;
            kill_tree(pid);
        } else if memory_limit_kb > 0 && rss > memory_limit_kb {
            mem_exceeded = true;
            kill_tree(pid);
        }
        if timed_out || mem_exceeded {
            status = child.wait().ok();
            kill_tree(pid);
            break;
        }
        std::thread::sleep(Duration::from_millis(10));
    }
    let _ = t_out.join();
    let _ = t_err.join();
    // 清理可能残留的同组后代
    kill_tree(pid);
    use std::os::unix::process::ExitStatusExt;
    let (stdout, stdout_truncated) = out_sink.lock().unwrap().clone();
    let (stderr, stderr_truncated) = err_sink.lock().unwrap().clone();
    let o = ProcOutcome {
        exit_code: status.and_then(|s| s.code()),
        signal: status.and_then(|s| s.signal()),
        stdout,
        stderr,
        stdout_truncated,
        stderr_truncated,
        peak_rss_kb: peak,
        timed_out,
        memory_exceeded: mem_exceeded,
        duration_ms: start.elapsed().as_millis() as u64,
        pid,
    };
    if ready.is_some() && !ready_ok {
        return Ok((o, None, false));
    }
    Ok((o, None, ready_ok))
}

pub struct ProcHandle {
    pub pid: u32,
}

type Sinks = (Arc<Mutex<(Vec<u8>, bool)>>, Arc<Mutex<(Vec<u8>, bool)>>);
pub(crate) static SERVICE_SINKS: Mutex<BTreeMap<u32, Sinks>> = Mutex::new(BTreeMap::new());

// ------------------------------------------------------------- receipts

pub struct InvokeOutcome {
    pub receipt: Json,
    pub exit: i32,
}

pub(crate) fn status_exit(status: &str) -> i32 {
    match status {
        "succeeded" => 0,
        "failed" => 1,
        "denied" | "invalid" => 2,
        "timed_out" => 3,
        "unavailable" => 4,
        "circuit_open" | "resource_rejected" => 5,
        "memory_exceeded" => 6,
        "unknown" => 7,
        _ => 1,
    }
}

pub(crate) struct ReceiptBuilder {
    pub(crate) j: Json,
    pub(super) timing: timing::BuiltinTiming,
}

impl ReceiptBuilder {
    pub(crate) fn new(invocation_id: &str, cap: &str) -> Self {
        let timing = timing::BuiltinTiming::new();
        let mut j = Json::obj();
        j.set("contract", Json::s(CONTRACT_VERSION));
        j.set("invocationId", Json::s(invocation_id));
        j.set("capabilityId", Json::s(cap));
        ReceiptBuilder { j, timing }
    }
    pub(crate) fn finish(mut self, status: &str, reason: Option<String>) -> InvokeOutcome {
        self.j.set("status", Json::s(status));
        if let Some(r) = reason {
            self.j.set("reason", Json::s(r));
        }
        if let Some(span) = self.timing.finish() {
            self.j.set("builtinTiming", span);
        }
        self.j.set("finishedAtMs", Json::n(now_ms() as f64));
        InvokeOutcome { receipt: self.j, exit: status_exit(status) }
    }
}

pub(crate) fn state_paths(state: &Path, id: &str) -> (PathBuf, PathBuf) {
    (state.join("receipts").join(format!("{id}.json")), state.join("started").join(id))
}

