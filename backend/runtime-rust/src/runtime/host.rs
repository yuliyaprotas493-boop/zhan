//! gen-runtime · 宿主资源事实：/proc 进程表、进程树 RSS 内存统计与进程树终止、宿主内存/CPU 资源读取。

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

// ---------------------------------------------------------------- /proc

pub(crate) fn read_proc_table() -> Vec<(u32, u32, u32)> {
    proc_snapshot().0
}

fn proc_snapshot() -> (Vec<(u32, u32, u32)>, u64) {
    // (pid, ppid, pgid)
    let mut out = Vec::new();
    let mut zombies = 0;
    if let Ok(rd) = fs::read_dir("/proc") {
        for e in rd.flatten() {
            let name = e.file_name();
            let Some(pid) = name.to_str().and_then(|s| s.parse::<u32>().ok()) else { continue };
            let Ok(stat) = fs::read_to_string(format!("/proc/{pid}/stat")) else { continue };
            let Some(close) = stat.rfind(')') else { continue };
            let mut f = stat[close + 1..].split_whitespace();
            let (Some(state), Some(parent), Some(group)) = (f.next(), f.next(), f.next()) else { continue };
            if state == "Z" { zombies += 1; }
            let ppid = parent.parse().unwrap_or(0);
            let pgid = group.parse().unwrap_or(0);
            out.push((pid, ppid, pgid));
        }
    }
    (out, zombies)
}

pub(crate) fn rss_kb(pid: u32) -> u64 {
    fs::read_to_string(format!("/proc/{pid}/status"))
        .ok()
        .and_then(|s| {
            s.lines()
                .find(|l| l.starts_with("VmRSS:"))
                .and_then(|l| l.split_whitespace().nth(1))
                .and_then(|n| n.parse().ok())
        })
        .unwrap_or(0)
}

/// 执行树 = 根进程的全部后代 ∪ 与根同进程组的进程（bwrap 会 setsid 出新会话）
pub(crate) fn tree_pids(root: u32) -> Vec<u32> {
    let table = read_proc_table();
    let root_pgid = table.iter().find(|t| t.0 == root).map(|t| t.2);
    let mut set: Vec<u32> = vec![root];
    let mut changed = true;
    while changed {
        changed = false;
        for (pid, ppid, pgid) in &table {
            if !set.contains(pid) && (set.contains(ppid) || Some(*pgid) == root_pgid) {
                set.push(*pid);
                changed = true;
            }
        }
    }
    set
}

pub(crate) fn tree_rss_kb(root: u32) -> u64 {
    tree_pids(root).iter().map(|p| rss_kb(*p)).sum()
}

pub(crate) fn kill_tree(root: u32) {
    let pids = tree_pids(root);
    for p in &pids {
        unsafe {
            kill(*p as i32, SIGKILL);
        }
    }
    unsafe {
        kill(-(root as i32), SIGKILL);
    }
}

#[derive(Debug, Clone, Default)]
pub struct HostResources {
    pub mem_total_kb: u64,
    pub mem_available_kb: u64,
    pub process_count: u64,
    pub zombie_count: u64,
    pub pid_headroom: Option<u64>,
    pub load1: f64,
    pub self_rss_kb: u64,
}

pub fn host_resources() -> HostResources {
    let mut h = HostResources::default();
    if let Ok(s) = fs::read_to_string("/proc/meminfo") {
        for l in s.lines() {
            let mut it = l.split_whitespace();
            match (it.next(), it.next()) {
                (Some("MemTotal:"), Some(v)) => h.mem_total_kb = v.parse().unwrap_or(0),
                (Some("MemAvailable:"), Some(v)) => h.mem_available_kb = v.parse().unwrap_or(0),
                _ => {}
            }
        }
    }
    let (table, zombies) = proc_snapshot();
    h.process_count = table.len() as u64;
    h.zombie_count = zombies;
    h.pid_headroom = super::capacity::pid_headroom(h.process_count);
    h.load1 = fs::read_to_string("/proc/loadavg").ok().and_then(|s| s.split_whitespace().next()?.parse().ok()).unwrap_or(0.0);
    h.self_rss_kb = rss_kb(unsafe { getpid() } as u32);
    h
}

impl HostResources {
    pub fn to_json(&self) -> Json {
        let mut j = Json::obj();
        j.set("memTotalKb", Json::n(self.mem_total_kb as f64));
        j.set("memAvailableKb", Json::n(self.mem_available_kb as f64));
        j.set("processCount", Json::n(self.process_count as f64));
        j.set("zombieCount", Json::n(self.zombie_count as f64));
        j.set("liveProcessCount", Json::n(self.process_count.saturating_sub(self.zombie_count) as f64));
        j.set("estimatedPidHeadroom", self.pid_headroom.map(|n| Json::n(n as f64)).unwrap_or(Json::Null));
        j.set("load1", Json::n((self.load1 * 100.0).round() / 100.0));
        j.set("runtimeRssKb", Json::n(self.self_rss_kb as f64));
        j
    }
}

