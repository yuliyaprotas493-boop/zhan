// Benchmark-only executable for sorted ASCII fixtures. No product protocol.
// Each line holds two sorted lists of name=digest entries separated by a tab.
// Compare the same bytes in one-shot, batched, and streaming calls.
use std::io::{self, BufRead, Write};
use std::time::Instant;

fn diff(line: &str) -> String {
    let (old, new) = line.split_once('\t').unwrap();
    fn entries(s: &str) -> impl Iterator<Item = (&str, &str)> {
        s.split_whitespace().map(|p| p.split_once('=').unwrap())
    }
    let (mut a, mut b) = (entries(old).peekable(), entries(new).peekable());
    let (mut added, mut modified, mut deleted) = (vec![], vec![], vec![]);
    while a.peek().is_some() || b.peek().is_some() {
        match (a.peek().copied(), b.peek().copied()) {
            (Some((x, u)), Some((y, v))) if x == y => {
                if u != v {
                    modified.push(x);
                }
                a.next();
                b.next();
            }
            (Some((x, _)), Some((y, _))) if x < y => {
                deleted.push(x);
                a.next();
            }
            (_, Some((y, _))) => {
                added.push(y);
                b.next();
            }
            (Some((x, _)), None) => {
                deleted.push(x);
                a.next();
            }
            _ => break,
        }
    }
    [added.join(" "), modified.join(" "), deleted.join(" ")].join("\t")
}

fn main() -> io::Result<()> {
    let ack = std::env::args().nth(1).as_deref() == Some("ack");
    let mut out = io::stdout().lock();
    for input in io::stdin().lock().lines() {
        let line = input?;
        let t = Instant::now();
        let result = if ack { String::new() } else { diff(&line) };
        writeln!(out, "{}\t{}", t.elapsed().as_nanos(), result)?;
        out.flush()?;
    }
    Ok(())
}
