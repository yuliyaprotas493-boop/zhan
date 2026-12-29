//! Private, empty, pre-created roots. Host owns framing, metadata and verification.
//! No replacement, following final symlinks, skipping partial writes or silent EOF.
use std::env;
use std::ffi::OsStr;
use std::fs::OpenOptions;
use std::io::{self, Read, Write};
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::OpenOptionsExt;
use std::path::{Component, Path};

fn main() -> io::Result<()> {
    let args: Vec<_> = env::args_os().skip(1).collect();
    if args.len() != 2 {
        return Err(io::ErrorKind::InvalidInput.into());
    }
    let mut stdin = io::stdin().lock();
    let mut header = [0; 8];
    let mut data = Vec::new();
    loop {
        stdin.read_exact(&mut header)?;
        let name_len = u32::from_le_bytes(header[..4].try_into().unwrap()) as usize;
        let size = u32::from_le_bytes(header[4..].try_into().unwrap()) as usize;
        if name_len == 0 && size == 0 {
            if stdin.read(&mut header)? != 0 {
                return Err(io::ErrorKind::InvalidData.into());
            }
            return Ok(());
        }
        if name_len == 0 || name_len > 4096 || size > (32 << 20) {
            return Err(io::ErrorKind::InvalidInput.into());
        }
        let mut name = vec![0; name_len];
        stdin.read_exact(&mut name)?;
        let rel = Path::new(OsStr::from_bytes(&name));
        if !rel.components().all(|c| matches!(c, Component::Normal(_))) {
            return Err(io::ErrorKind::InvalidInput.into());
        }
        data.resize(size, 0);
        stdin.read_exact(&mut data)?;
        for root in &args {
            let mut file = OpenOptions::new()
                .create_new(true)
                .write(true)
                .mode(0o600)
                .open(Path::new(root).join(rel))?;
            file.write_all(&data)?;
            file.flush()?;
        }
    }
}
