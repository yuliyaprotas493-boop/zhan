//! Cross-process intervals for in-process builtins only. Never derive these from
//! wall time, a per-process origin, a pid alone, or rounded millisecond durations.
use super::{sha256_hex, Json};
use std::{fs, io::ErrorKind, path::Path};

#[cfg(all(target_os = "linux", target_pointer_width = "64"))]
fn monotonic_ns() -> Option<u64> {
    // std::time::Instant deliberately has no public absolute epoch.
    #[repr(C)]
    struct Timespec {
        sec: i64,
        nsec: i64,
    }
    extern "C" {
        fn clock_gettime(clock: i32, result: *mut Timespec) -> i32;
    }
    const CLOCK_MONOTONIC: i32 = 1;
    let mut ts = Timespec { sec: 0, nsec: 0 };
    // SAFETY: Linux LP64 timespec consists of two signed 64-bit fields. The
    // pointer is writable, aligned, valid for this call and not retained by libc.
    if unsafe { clock_gettime(CLOCK_MONOTONIC, &mut ts) } != 0
        || !(0..1_000_000_000).contains(&ts.nsec)
    {
        return None;
    }
    u64::try_from(ts.sec).ok()?.checked_mul(1_000_000_000)?.checked_add(ts.nsec as u64)
}

#[cfg(not(all(target_os = "linux", target_pointer_width = "64")))]
fn monotonic_ns() -> Option<u64> {
    None
}

fn namespace(link: &Path, kind: &str) -> Option<u64> {
    let target = fs::read_link(link).ok()?;
    let id = target.to_str()?.strip_prefix(kind)?.strip_prefix(":[")?.strip_suffix(']')?;
    if !id.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    id.parse().ok().filter(|n| *n > 0)
}

fn scope(boot: &str, thread: &Path) -> Option<String> {
    let boot = boot.trim();
    if boot.len() != 36 || boot == "00000000-0000-0000-0000-000000000000"
        || !boot.bytes().enumerate().all(|(i, b)| match i {
            8 | 13 | 18 | 23 => b == b'-',
            _ => b.is_ascii_hexdigit(),
        })
    {
        return None;
    }
    let ns = thread.join("ns");
    let pid = namespace(&ns.join("pid"), "pid")?;
    let time = match fs::symlink_metadata(ns.join("time")) {
        Ok(_) => namespace(&ns.join("time"), "time")?.to_string(),
        // Kernels without CONFIG_TIME_NS expose none of these entries. A
        // partial view, malformed link or access error is not a shared clock.
        Err(e) if e.kind() == ErrorKind::NotFound => {
            for path in [ns.join("time_for_children"), thread.join("timens_offsets")] {
                if fs::symlink_metadata(path).err()?.kind() != ErrorKind::NotFound {
                    return None;
                }
            }
            "global".to_owned()
        }
        Err(_) => return None,
    };
    Some(sha256_hex(format!("builtin-v1/{boot}/{pid}/{time}").as_bytes()))
}

pub(super) struct BuiltinTiming {
    received: Option<u64>,
    started: Option<u64>,
    ended: Option<u64>,
}

impl BuiltinTiming {
    pub(super) fn new() -> Self {
        Self { received: monotonic_ns(), started: None, ended: None }
    }

    pub(super) fn measure<T>(&mut self, run: impl FnOnce() -> T) -> T {
        self.started = monotonic_ns();
        let result = run();
        self.ended = monotonic_ns();
        result
    }

    pub(super) fn finish(self) -> Option<Json> {
        let (received, started, ended) = (self.received?, self.started?, self.ended?);
        let boot = fs::read_to_string("/proc/sys/kernel/random/boot_id").ok()?;
        let scope = scope(&boot, Path::new("/proc/thread-self"))?;
        let finished = monotonic_ns()?;
        if !(received <= started && started <= ended && ended <= finished) {
            return None;
        }
        let mut j = Json::obj();
        j.set("clock", Json::s("CLOCK_MONOTONIC"));
        j.set("scope", Json::s(scope));
        j.set("runtimePid", Json::n(std::process::id()));
        // Strings preserve ns beyond the exact integer range of f64 / JS numbers.
        j.set("receivedNs", Json::s(received.to_string()));
        j.set("startedNs", Json::s(started.to_string()));
        j.set("endedNs", Json::s(ended.to_string()));
        j.set("finishedNs", Json::s(finished.to_string()));
        Some(j)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::runtime::{process::ReceiptBuilder, sandbox::now_ms};
    use std::os::unix::fs::symlink;

    #[test]
    fn completion_belongs_to_finish_even_without_execution() {
        for status in ["invalid", "denied", "resource_rejected", "unavailable", "unknown",
                       "circuit_open", "failed", "timed_out", "memory_exceeded", "succeeded"] {
            let rb = ReceiptBuilder::new("one", "unit");
            assert!(rb.j.get("finishedAtMs").is_none());
            let before = now_ms();
            let out = rb.finish(status, None);
            let ms = out.receipt.get("finishedAtMs").unwrap().as_u64().unwrap();
            assert!(before <= ms && ms <= now_ms());
            assert!(out.receipt.get("builtinTiming").is_none());
        }
    }

    #[test]
    fn incomplete_or_backwards_samples_are_omitted() {
        for triple in [(None, Some(1), Some(2)), (Some(0), None, Some(1)),
                       (Some(0), Some(1), None), (Some(3), Some(1), Some(2)),
                       (Some(1), Some(3), Some(2)), (Some(1), Some(2), Some(u64::MAX))] {
            let (received, started, ended) = triple;
            assert!(BuiltinTiming { received, started, ended }.finish().is_none());
        }
    }

    #[test]
    fn scope_requires_a_valid_boot_and_unambiguous_namespaces() {
        let root = std::env::temp_dir().join(format!("gen-rt-scope-{}-{}", std::process::id(), now_ms()));
        fs::create_dir(&root).unwrap();
        let ns = root.join("ns");
        fs::create_dir(&ns).unwrap();
        let boot = "11111111-2222-3333-4444-555555555555";
        assert!(scope(boot, &root).is_none());
        symlink("pid:[12]", ns.join("pid")).unwrap();
        let global = scope(boot, &root).unwrap();
        assert_eq!(global.len(), 64);
        assert!(scope("", &root).is_none());
        assert!(scope("00000000-0000-0000-0000-000000000000", &root).is_none());
        assert_ne!(scope(&boot.replace('1', "2"), &root).unwrap(), global);

        fs::write(root.join("timens_offsets"), "").unwrap();
        assert!(scope(boot, &root).is_none());
        fs::remove_file(root.join("timens_offsets")).unwrap();
        symlink("time:[24]", ns.join("time_for_children")).unwrap();
        assert!(scope(boot, &root).is_none());
        symlink("unknown", ns.join("time")).unwrap();
        assert!(scope(boot, &root).is_none());
        fs::remove_file(ns.join("time")).unwrap();
        symlink("time:[24]", ns.join("time")).unwrap();
        let first = scope(boot, &root).unwrap();
        assert_ne!(first, global);
        fs::remove_file(ns.join("time")).unwrap();
        symlink("time:[25]", ns.join("time")).unwrap();
        assert_ne!(first, scope(boot, &root).unwrap());
        fs::remove_dir_all(root).unwrap();
    }
}
