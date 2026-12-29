//! A zombie no longer runs, but still occupies a PID. Count both forms of pressure.
//! An incomplete reading must never allow discounting any process-table entry.
use super::{HostResources, Policy};
use std::{fs, path::Path};

const MIN_FREE_TASKS: u64 = 16;

fn limit(s: &str) -> Option<u64> {
    match s.trim() {
        "max" | "unlimited" => Some(u64::MAX),
        v => v.parse().ok(),
    }
}

fn cgroup_headroom(root: &Path, group: &str) -> Option<u64> {
    let relative = group.strip_prefix('/')?;
    if relative.split('/').any(|part| matches!(part, "." | "..")) {
        return None;
    }
    let mut slots = u64::MAX;
    let leaf = root.join(relative);
    for level in leaf.ancestors() {
        if !level.starts_with(root) { break; }
        let max = limit(&fs::read_to_string(level.join("pids.max")).ok()?)?;
        let current = fs::read_to_string(level.join("pids.current")).ok()?.trim().parse().ok()?;
        slots = slots.min(max.saturating_sub(current));
    }
    Some(slots)
}

pub(super) fn pid_headroom(total: u64) -> Option<u64> {
    // Use task counts, not just process leaders. The host-wide figure is also
    // a conservative upper estimate for this user's share of the task table.
    let tasks: u64 = fs::read_to_string("/proc/loadavg").ok()?.split_whitespace().nth(3)?
        .split_once('/')?.1.parse().ok()?;
    let user = fs::read_to_string("/proc/self/limits").ok()?.lines()
        .find_map(|line| line.strip_prefix("Max processes"))?
        .split_whitespace().next().and_then(limit)?;
    let threads = limit(&fs::read_to_string("/proc/sys/kernel/threads-max").ok()?)?;
    let pid_max = limit(&fs::read_to_string("/proc/sys/kernel/pid_max").ok()?)?;
    let controllers = fs::read_to_string("/proc/self/cgroup").ok()?;
    let group = controllers.lines().find_map(|line| line.strip_prefix("0::"))?;
    let slots = cgroup_headroom(Path::new("/sys/fs/cgroup"), group)?;
    Some(slots.min(threads.min(user).min(pid_max).saturating_sub(total.max(tasks))))
}

pub(super) fn process_pressure(h: &HostResources, policy: &Policy) -> Option<String> {
    let cap = policy.max_host_processes;
    if h.process_count == 0 || h.zombie_count >= h.process_count {
        return Some("no usable host process sample".into());
    }
    if let Some(free) = h.pid_headroom {
        if free < MIN_FREE_TASKS {
            return Some(format!("PID headroom {free} < reserve {MIN_FREE_TASKS}"));
        }
    }
    // Only the default load watermark distinguishes stopped tasks from exited
    // ones. Keep room for a full watermark of additional task slots. A missing
    // sub-controller, custom process cap, or low headroom retains the old gate.
    let discount = !policy.strict_process_count && cap == Policy::default().max_host_processes
        && matches!(h.pid_headroom, Some(free) if free >= cap);
    let count = if discount { h.process_count - h.zombie_count } else { h.process_count };
    (count > cap).then(||format!("process count {count} > limit {cap}"))
}

#[cfg(test)]
mod tests {
    use super::*;
    fn sample(n: u64, zombies: u64, slots: Option<u64>) -> HostResources {
        HostResources {process_count:n, zombie_count:zombies, pid_headroom:slots, ..Default::default()}
    }

    #[test]
    fn no_discount_with_pressure_or_ambiguous_coverage() {
        let policy = Policy::default();
        for slots in [None, Some(0), Some(4095)] {
            assert!(process_pressure(&sample(4150,4020,slots),&policy).is_some());
        }
        assert!(process_pressure(&sample(90,70,Some(5)),&policy).is_some());
        assert!(process_pressure(&sample(0,0,None),&policy).is_some());
        assert!(process_pressure(&sample(2,2,Some(8000)),&policy).is_some());
        assert!(process_pressure(&sample(90,0,None),&policy).is_none());
    }

    #[test]
    fn retain_explicit_limits_and_the_live_load_gate() {
        let mut p = Policy::default();
        let old = sample(4210,3960,Some(4096));
        assert!(process_pressure(&old,&p).is_none());
        assert!(process_pressure(&sample(4200,103,Some(8400)),&p).is_some());
        assert!(process_pressure(&sample(4200,104,Some(8400)),&p).is_none());
        p.strict_process_count = true;
        assert!(process_pressure(&old,&p).is_some());
        p.strict_process_count = false;
        p.max_host_processes = 400;
        assert!(process_pressure(&old,&p).is_some());
    }

    #[test]
    fn read_parent_limit_and_reject_unresolved_paths() {
        let root = std::env::temp_dir().join(format!("zhan-pids-{}",std::process::id()));
        fs::create_dir(&root).unwrap();
        let child = root.join("child");
        fs::create_dir(&child).unwrap();
        for (d, max, used) in [(&root,"30","23"),(&child,"max","7")] {
            fs::write(d.join("pids.max"),max).unwrap();
            fs::write(d.join("pids.current"),used).unwrap();
        }
        assert_eq!(cgroup_headroom(&root,"/child"),Some(7));
        assert_eq!(cgroup_headroom(&root,"/"),Some(7));
        assert_eq!(cgroup_headroom(&root,"/child/.."),None);
        assert_eq!(cgroup_headroom(&root,"/missing"),None);
        fs::write(child.join("pids.max"),"5").unwrap();
        assert_eq!(cgroup_headroom(&root,"/child"),Some(0));
        fs::write(child.join("pids.current"),"bad").unwrap();
        assert_eq!(cgroup_headroom(&root,"/child"),None);
        fs::remove_dir_all(root).unwrap();
    }
}
