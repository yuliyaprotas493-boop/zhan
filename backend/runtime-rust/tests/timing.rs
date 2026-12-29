//! Verify the shipped CLI across distinct processes, including idempotent replay.
use gen_runtime::json::{self, Json};
use std::fs;
use std::io::Write;
use std::path::PathBuf;
use std::process::{Command, Stdio};

struct Fixture(PathBuf);

impl Fixture {
    fn new(case: &str) -> Self {
        let root = std::env::temp_dir().join(format!("gen-rt-timing-{}-{case}", std::process::id()));
        fs::create_dir(&root).unwrap();
        Self(root)
    }

    fn invoke(&self, id: &str, path: &str, status: &str, extra: &[&str]) -> (u32, Json) {
        let mut child = Command::new(env!("CARGO_BIN_EXE_gen-runtime"))
            .args(["invoke", "--stdin", "--state-dir"]).arg(&self.0)
            .args(extra).stdin(Stdio::piped()).stdout(Stdio::piped()).spawn().unwrap();
        let pid = child.id();
        let request = format!(
            r#"{{"invocationId":"{id}", "capabilityId":"fn.sha256", "input":{{"path":"{path}"}},"grant":{{"capabilities":["fn.sha256"],"workspace":{}}}}}"#,
            Json::s(self.0.to_string_lossy()).to_string_compact()
        );
        child.stdin.take().unwrap().write_all(request.as_bytes()).unwrap();
        let out = child.wait_with_output().unwrap();
        let receipt = json::parse(std::str::from_utf8(&out.stdout).unwrap()).unwrap();
        assert_eq!(receipt.get("status").unwrap().as_str(), Some(status), "{receipt:?}");
        assert!(receipt.get("finishedAtMs").unwrap().as_u64().unwrap() > 0);
        (pid, receipt)
    }
}

impl Drop for Fixture {
    fn drop(&mut self) {
        fs::remove_dir_all(&self.0).unwrap();
    }
}

#[test]
fn preflight_and_unresolved_attempts_have_no_execution_span() {
    let f = Fixture::new("admission");
    for (id, status, args) in [
        ("bad/id", "invalid", &[][..]),
        ("refuse", "resource_rejected", &["--max-concurrent", "0"][..]),
    ] {
        let (_, r) = f.invoke(id, "file", status, args);
        assert!(r.get("builtinTiming").is_none());
    }
    fs::write(f.0.join("started/unresolved"), "1").unwrap();
    let (_, r) = f.invoke("unresolved", "file", "unknown", &[]);
    assert!(r.get("builtinTiming").is_none());
}

#[test]
fn original_timing_is_not_rewritten_on_replay() {
    let f = Fixture::new("replay");
    fs::write(f.0.join("file"), "abc").unwrap();
    let (_, r) = f.invoke("new", "file", "succeeded", &[]);
    let (_, replay) = f.invoke("new", "file", "succeeded", &[]);
    assert_eq!(replay.get("replayed"), Some(&Json::Bool(true)));
    assert_eq!(r.get("builtinTiming"), replay.get("builtinTiming"));
    assert_eq!(r.get("finishedAtMs"), replay.get("finishedAtMs"));

    fs::write(f.0.join("receipts/legacy.json"), r#"{"status":"succeeded", "finishedAtMs":7}"#).unwrap();
    let (_, old) = f.invoke("legacy", "file", "succeeded", &[]);
    assert_eq!(old.get("finishedAtMs").unwrap().as_u64(), Some(7));
    assert!(old.get("builtinTiming").is_none());
}

#[cfg(all(target_os = "linux", target_pointer_width = "64"))]
#[test]
fn returned_builtin_attempts_share_the_same_monotonic_epoch() {
    let f = Fixture::new("epochs");
    fs::write(f.0.join("file"), "abc").unwrap();
    let mut prior = None;
    let mut pids = std::collections::HashSet::new();
    for (id, path, status) in [
        ("a", "file", "succeeded"), ("b", "file", "succeeded"),
        ("c", "missing", "failed"), ("d", "../outside", "denied"),
    ] {
        let (pid, receipt) = f.invoke(id, path, status, &[]);
        assert!(pids.insert(pid));
        let disk = fs::read_to_string(f.0.join(format!("receipts/{id}.json"))).unwrap();
        let raw = json::parse(&disk).unwrap();
        let t = receipt.get("builtinTiming").unwrap();
        assert_eq!(raw.get("builtinTiming"), Some(t));
        assert_eq!(t.get("clock").unwrap().as_str(), Some("CLOCK_MONOTONIC"));
        assert_eq!(t.get("runtimePid").unwrap().as_u64(), Some(u64::from(pid)));
        let scope = t.get("scope").unwrap().as_str().unwrap();
        assert_eq!(scope.len(), 64);
        assert!(scope.bytes().all(|b| b.is_ascii_hexdigit()));
        let ns = ["receivedNs", "startedNs", "endedNs", "finishedNs"]
            .map(|k| t.get(k).unwrap().as_str().unwrap().parse::<u64>().unwrap());
        assert!(ns.windows(2).all(|pair| pair[0] <= pair[1]));
        if let Some((last_scope, last_finish)) = prior {
            assert_eq!(scope, last_scope);
            assert!(last_finish <= ns[0]);
        }
        prior = Some((scope.to_owned(), ns[3]));
    }
}
