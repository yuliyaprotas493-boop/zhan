//! gen-runtime CLI：统一能力调用入口（JSON in / JSON out）
//!
//!   gen-runtime catalog [--registry FILE]...
//!   gen-runtime invoke (--request FILE | --stdin) [--state-dir DIR] [--registry FILE]...
//!                [--min-available-mb N] [--max-concurrent N] [--max-processes N] [--max-output-bytes N]
//!   gen-runtime receipt <invocationId> --state-dir DIR
//!   gen-runtime resources
//!
//! invoke 退出码：0 succeeded / 1 failed / 2 denied|invalid / 3 timed_out /
//!               4 unavailable / 5 circuit_open|resource_rejected / 6 memory_exceeded / 7 unknown
use gen_runtime::json::{self, Json};
use gen_runtime::runtime::{host_resources, invoke, Policy, Registry, CONTRACT_VERSION};
use std::fs;
use std::io::Read;
use std::path::{Path, PathBuf};
use std::process::exit;

fn usage() -> ! {
    eprintln!("usage: gen-runtime catalog|invoke|receipt|resources ...");
    exit(64)
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let Some(cmd) = args.first() else { usage() };
    let opt = |name: &str| -> Option<String> {
        args.iter().position(|a| a == name).and_then(|i| args.get(i + 1).cloned())
    };
    let opts_all = |name: &str| -> Vec<String> {
        args.iter().enumerate().filter(|(_, a)| *a == name).filter_map(|(i, _)| args.get(i + 1).cloned()).collect()
    };
    let mut registry = Registry::with_builtins();
    for f in opts_all("--registry") {
        match registry.load_file(Path::new(&f)) {
            Ok(_) => {}
            Err(e) => {
                eprintln!("registry error: {e}");
                exit(65)
            }
        }
    }
    match cmd.as_str() {
        "catalog" => println!("{}", registry.catalog_json().to_string_pretty()),
        "resources" => {
            let mut j = host_resources().to_json();
            j.set("contract", Json::s(CONTRACT_VERSION));
            j.set("sandboxEngine", gen_runtime::runtime::sandbox_engine().map(Json::s).unwrap_or(Json::Null));
            println!("{}", j.to_string_pretty());
        }
        "receipt" => {
            let Some(id) = args.get(1) else { usage() };
            let dir = opt("--state-dir").unwrap_or_else(|| ".gen-runtime".into());
            let p = PathBuf::from(&dir).join("receipts").join(format!("{id}.json"));
            match fs::read_to_string(&p) {
                Ok(s) => println!("{s}"),
                Err(_) => {
                    if PathBuf::from(&dir).join("started").join(id).exists() {
                        println!("{{\"invocationId\":\"{id}\",\"status\":\"unknown\"}}");
                        exit(7)
                    }
                    eprintln!("no receipt for {id}");
                    exit(2)
                }
            }
        }
        "invoke" => {
            let text = if args.iter().any(|a| a == "--stdin") {
                let mut s = String::new();
                std::io::stdin().read_to_string(&mut s).ok();
                s
            } else if let Some(f) = opt("--request") {
                match fs::read_to_string(&f) {
                    Ok(s) => s,
                    Err(e) => {
                        eprintln!("read request {f}: {e}");
                        exit(66)
                    }
                }
            } else {
                usage()
            };
            let req = match json::parse(&text) {
                Ok(v) => v,
                Err(e) => {
                    println!("{{\"contract\":\"{CONTRACT_VERSION}\",\"status\":\"invalid\",\"reason\":\"request JSON: {}\"}}", e.replace('"', "'"));
                    exit(2)
                }
            };
            let mut policy = Policy::default();
            if let Some(v) = opt("--min-available-mb").and_then(|v| v.parse().ok()) {
                policy.min_available_mb = v;
            }
            if let Some(v) = opt("--max-concurrent").and_then(|v| v.parse().ok()) {
                policy.max_concurrent = v;
            }
            if let Some(v) = opt("--max-processes").and_then(|v| v.parse().ok()) {
                policy.max_host_processes = v;
                policy.strict_process_count = true;
            }
            if let Some(v) = opt("--max-output-bytes").and_then(|v| v.parse().ok()) {
                policy.max_output_bytes = v;
            }
            if let Some(v) = opt("--breaker-failures").and_then(|v| v.parse().ok()) {
                policy.breaker_failures = v;
            }
            if let Some(v) = opt("--breaker-cooldown-ms").and_then(|v| v.parse().ok()) {
                policy.breaker_cooldown_ms = v;
            }
            let state = PathBuf::from(opt("--state-dir").unwrap_or_else(|| ".gen-runtime".into()));
            let out = invoke(&registry, &policy, &state, &req);
            println!("{}", out.receipt.to_string_pretty());
            exit(out.exit)
        }
        _ => usage(),
    }
}
