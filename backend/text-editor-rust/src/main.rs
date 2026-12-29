//! One request per process, all integers unsigned 32-bit big endian.
//! ZTE1, file count, old, new, originals in order -> ZTR1, same count, results.
//! Every string has a byte-length prefix. No names, options or separators.
use std::io::{self, Read, Write};
use std::process::ExitCode;

const FILE_LIMIT: usize = 2 * 1024 * 1024;
const TOTAL_LIMIT: usize = 2 * FILE_LIMIT;
const MATCH_LIMIT: usize = 4096;

fn read_four(input: &mut impl Read) -> Result<[u8; 4], ()> {
    let mut bytes = [0; 4];
    input.read_exact(&mut bytes).map_err(|_| ())?;
    Ok(bytes)
}

fn string(input: &mut impl Read, limit: usize) -> Result<String, ()> {
    let len = u32::from_be_bytes(read_four(input)?) as usize;
    if len > limit {
        return Err(());
    }
    let mut bytes = vec![0; len];
    input.read_exact(&mut bytes).map_err(|_| ())?;
    String::from_utf8(bytes).map_err(|_| ())
}

// Grammar and JSON validation belong to admission and independent review.
// Keep the binary's own allocation and search limits independent of either.
fn term(input: &mut impl Read) -> Result<String, ()> {
    let text = string(input, 4 * 96)?;
    if text.is_empty()
        || text.trim() != text
        || text.chars().count() > 96
        || text.contains(char::is_control)
        || text.contains(['"', '“', '”', '「', '」', '\\', '\u{2028}', '\u{2029}'])
    {
        return Err(());
    }
    Ok(text)
}

fn revise(input: &mut impl Read) -> Result<Vec<u8>, ()> {
    if &read_four(input)? != b"ZTE1" {
        return Err(());
    }
    let count = u32::from_be_bytes(read_four(input)?);
    if !(1..=99).contains(&count) {
        return Err(());
    }
    let before = term(input)?;
    let after = term(input)?;
    if before == after {
        return Err(());
    }

    let mut reply = b"ZTR1".to_vec();
    reply.extend(count.to_be_bytes());
    let mut source_left = TOTAL_LIMIT;
    let mut result_left = TOTAL_LIMIT;
    let mut matches_left = MATCH_LIMIT;
    let mut changed = 0;
    for _ in 0..count {
        let source = string(input, FILE_LIMIT.min(source_left))?;
        source_left -= source.len();
        if source.contains('\0')
            || source
                .match_indices('\r')
                .any(|(i, _)| source.as_bytes().get(i + 1) != Some(&b'\n'))
        {
            return Err(());
        }
        // Collect only source offsets. Never rescan replacements or build an
        // expanded string before the output byte budget is known.
        let starts: Vec<_> = source
            .match_indices(&before)
            .take(matches_left + 1)
            .map(|(i, _)| i)
            .collect();
        if !starts.is_empty() {
            changed += 1;
        }
        if changed > 4 || starts.len() > matches_left {
            return Err(());
        }
        matches_left -= starts.len();
        let len = source.len() - starts.len() * before.len() + starts.len() * after.len();
        if len > FILE_LIMIT.min(result_left) {
            return Err(());
        }
        result_left -= len;
        reply.extend((len as u32).to_be_bytes());
        let mut cursor = 0;
        for start in starts {
            reply.extend_from_slice(&source.as_bytes()[cursor..start]);
            reply.extend_from_slice(after.as_bytes());
            cursor = start + before.len();
        }
        reply.extend_from_slice(&source.as_bytes()[cursor..]);
    }
    if changed == 0 || input.read(&mut [0]).map_err(|_| ())? != 0 {
        return Err(());
    }
    Ok(reply)
}

fn run() -> Result<(), ()> {
    if std::env::args_os().len() != 1 {
        return Err(());
    }
    let reply = revise(&mut io::stdin().lock())?;
    let mut out = io::stdout().lock();
    out.write_all(&reply).map_err(|_| ())?;
    out.flush().map_err(|_| ())
}

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(()) => ExitCode::FAILURE,
    }
}
