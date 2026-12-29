//! gen-runtime 核心：统一能力抽象 + 真实本地执行。
//!
//! 按职责拆分为子模块：registry（能力注册表与层级 Provider）、host（宿主资源与进程树）、
//! sandbox（执行策略、bwrap 隔离与路径约束）、process（受监控进程与回执）、invoke（调用入口）、
//! carriers（Function/Module/Command/Local Service 载体）、builtin（内置能力与摘要）。

pub(crate) use crate::json::{self, Json};
pub(crate) use std::collections::BTreeMap;
pub(crate) use std::fs;
pub(crate) use std::io::{Read, Write};
pub(crate) use std::net::{SocketAddr, TcpStream};
pub(crate) use std::path::{Path, PathBuf};
pub(crate) use std::process::{Command, Stdio};
pub(crate) use std::sync::{Arc, Mutex};
pub(crate) use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

pub(crate) mod registry;
pub(crate) mod host;
mod capacity;
pub(crate) mod sandbox;
pub(crate) mod process;
pub(crate) mod invoke;
pub(crate) mod carriers;
pub(crate) mod builtin;
mod timing;

use registry::*;
use host::*;
use sandbox::*;
use process::*;
use invoke::*;
use carriers::*;
use builtin::*;
// 对外公开 API 与拆分前保持一致
pub use registry::{Binding, Descriptor, ProviderRequest, Registry, Tier, TierProvider, UnimplementedProvider, CONTRACT_VERSION};
pub use host::{host_resources, HostResources};
pub use sandbox::{sandbox_engine, Policy};
pub use process::ProcHandle;
pub use invoke::invoke;
pub use builtin::sha256_hex;
