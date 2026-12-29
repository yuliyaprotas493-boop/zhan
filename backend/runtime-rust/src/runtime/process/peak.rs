//! A full /proc scan may outlast a short sandboxed interpreter. Capture
//! VmHWM while it lives. Never use a process-wide child accumulator.
use std::fs::{self, File};
use std::io::{Read, Seek};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Arc;
use std::time::Duration;

fn status(file: &mut File, text: &mut String) -> Option<()> {
    text.clear();
    file.rewind().ok()?;
    file.read_to_string(text).ok()?;
    Some(())
}

fn field(text: &str, name: &str) -> Option<u32> {
    text.lines().find_map(|line| line.strip_prefix(name)?.split_whitespace().next()?.parse().ok())
}

fn child(text: &str, parent: u32, inner: &str) -> bool {
    field(text, "PPid:") == Some(parent)
        && text.lines().any(|l| l.starts_with("NSpid:") && l.split_whitespace().last() == Some(inner))
}

fn payload(root: u32) -> Option<File> {
    // Only a search shortcut. At PID wrap or under heavy churn this extra
    // observation may be absent. The normal process tree scan is unchanged.
    let mut candidates = fs::read_dir("/proc").ok()?.flatten()
        .filter_map(|e| e.file_name().to_str()?.parse::<u32>().ok())
        .filter(|pid| *pid > root).take(96);
    // Our bwrap configuration forks a PID namespace init and its PID 2.
    let mut text = String::new();
    let (init, mut parent) = candidates.find_map(|pid| {
        let mut file = File::open(format!("/proc/{pid}/status")).ok()?;
        status(&mut file, &mut text)?;
        child(&text, root, "1").then_some((pid, file))
    })?;
    for pid in candidates {
        let Ok(mut file) = File::open(format!("/proc/{pid}/status")) else { continue };
        if status(&mut file, &mut text).is_some() && child(&text, init, "2") {
            // Retain the procfs handles. They cannot target recycled PIDs.
            status(&mut parent, &mut text)?;
            return child(&text, root, "1").then_some(file);
        }
    }
    None
}

pub(super) fn watch(root: u32) -> Arc<AtomicU64> {
    let peak = Arc::new(AtomicU64::new(0));
    let sink = Arc::downgrade(&peak);
    // A failed observer never affects launch, enforcement or exit status.
    let _ = std::thread::Builder::new().spawn(move || {
        for _ in 0..4 {
            std::thread::sleep(Duration::from_millis(2));
            if sink.strong_count() == 0 { return }
            let Some(mut file) = payload(root) else { continue };
            let mut text = String::new();
            for _ in 0..40 {
                if status(&mut file, &mut text).is_none() { return }
                let Some(hwm) = field(&text, "VmHWM:") else { return };
                let Some(out) = sink.upgrade() else { return };
                out.fetch_max(u64::from(hwm), Ordering::Relaxed);
                drop(out);
                std::thread::sleep(Duration::from_millis(1));
            }
            return;
        }
    });
    peak
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::runtime::sandbox::bwrap_prefix;
    use std::io::Read;
    use std::process::{Child, Command, Stdio};

    #[test]
    fn live_sandbox_peaks_are_independent_after_memory_was_released() {
        // Hold both payloads at stdin after freeing their buffers. The
        // observer starts only then, so live RSS cannot stand in for VmHWM.
        let root = std::env::temp_dir().join(format!("gen-peak-{}", std::process::id()));
        fs::create_dir(&root).unwrap();
        let start = |mib: u32| -> Child {
            let dir = root.join(mib.to_string());
            fs::create_dir(&dir).unwrap();
            let args = bwrap_prefix(&dir, false);
            let mut child = Command::new(&args[0])
                .args(&args[1..]).args(["python3", "-c"])
                .arg(format!("import sys; a=bytearray({mib}<<20); del a; print('!',flush=True); sys.stdin.readline()"))
                .env_clear().envs(crate::runtime::sandbox::scrubbed_env(&dir))
                .stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().unwrap();
            child.stdout.take().unwrap().read_exact(&mut [0u8]).unwrap();
            child
        };
        let mut large = start(32);
        let mut small = start(0);
        let high = watch(large.id());
        let low = watch(small.id());
        for _ in 0..100 {
            if high.load(Ordering::Relaxed) > 0 && low.load(Ordering::Relaxed) > 0 { break }
            std::thread::sleep(Duration::from_millis(5));
        }
        assert!(large.wait().unwrap().success());
        assert!(small.wait().unwrap().success());
        fs::remove_dir_all(root).unwrap();
        assert!(high.load(Ordering::Relaxed) >= 32 * 1024);
        assert!((1000..32 * 1024).contains(&low.load(Ordering::Relaxed)));
    }
}
