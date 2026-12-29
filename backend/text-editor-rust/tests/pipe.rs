//! Exercise the release binary's public pipe, including its no-partial-output rule.
use std::io::Write;
use std::process::{Command, Stdio};

fn frame(tag: &[u8], count: u32, fields: &[&[u8]]) -> Vec<u8> {
    let mut buf = tag.to_vec();
    buf.extend(count.to_be_bytes());
    for field in fields {
        buf.extend((field.len() as u32).to_be_bytes());
        buf.extend_from_slice(field);
    }
    buf
}

fn send(request: &[u8], expected: Option<Vec<u8>>) {
    let mut child = Command::new(env!("CARGO_BIN_EXE_zhan-text-edit"))
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    // A rejected length may close the pipe before the invalid body is sent.
    let written = child.stdin.take().unwrap().write_all(request);
    let output = child.wait_with_output().unwrap();
    assert_eq!(output.status.success(), expected.is_some());
    assert!(output.stderr.is_empty());
    if let Some(reply) = expected {
        written.unwrap();
        assert_eq!(reply.len(), output.stdout.len());
        assert!(reply == output.stdout);
    } else {
        assert!(output.stdout.is_empty());
    }
}

#[test]
fn complete_batch_in_original_order() {
    let source = "🌙🌙🌙\r\n\t🌙🌙".as_bytes();
    let result = "🌙!🌙\r\n\t🌙!".as_bytes();
    let fields = ["🌙🌙".as_bytes(), "🌙!".as_bytes(), b"", source, b"*\n"];
    send(
        &frame(b"ZTE1", 3, &fields),
        Some(frame(b"ZTR1", 3, &[b"", result, b"*\n"])),
    );
}

#[test]
fn rejects_bad_framing_and_terms() {
    let mut good = frame(b"ZTE1", 1, &[b"a", b"b", b"a"]);
    for end in [0, 4, 7, 10, good.len() - 1] {
        send(&good[..end], None);
    }
    good.push(0);
    send(&good, None);
    send(&frame(b"ZTE2", 1, &[b"a", b"b", b"a"]), None);
    send(&frame(b"ZTE1", 0, &[b"a", b"b"]), None);
    let mut too_many = vec![b"".as_slice(); 102];
    too_many[..3].copy_from_slice(&[b"a", b"b", b"a"]);
    send(&frame(b"ZTE1", 100, &too_many), None);
    send(b"ZTE1\0\0\0\x01\xff\xff\xff\xff", None);
    for term in [b"".as_slice(), b"a", b"b\n", b"\xff", &[b'b'; 97]] {
        send(&frame(b"ZTE1", 1, &[b"a", term, b"a"]), None);
    }
}

#[test]
fn late_failure_discards_earlier_changes() {
    for bad in [b"\xff".as_slice(), b"\r", b"\0", &[b'a'; 4096]] {
        send(&frame(b"ZTE1", 2, &[b"a", b"x", b"a", bad]), None);
    }
    send(&frame(b"ZTE1", 1, &[b"a", b"x", b"no"]), None);
    send(
        &frame(b"ZTE1", 5, &[b"a", b"x", b"a", b"a", b"a", b"a", b"a"]),
        None,
    );
}

#[test]
fn respects_match_and_file_count_boundaries() {
    let mut fields = vec![b"".as_slice(); 101];
    fields[0] = b"a";
    fields[1] = b"aa";
    for field in &mut fields[2..6] {
        *field = &[b'a'; 1024];
    }
    let request = frame(b"ZTE1", 99, &fields);
    for field in &mut fields[2..6] {
        *field = &[b'a'; 2048];
    }
    send(&request, Some(frame(b"ZTR1", 99, &fields[2..])));
}

#[test]
fn byte_budgets_apply_in_both_directions() {
    let size = 2 * 1024 * 1024;
    let mut full = vec![b'x'; size];
    full[0] = b'a';
    let padding = vec![b'x'; size];
    send(&frame(b"ZTE1", 1, &[b"a", b"bb", &full]), None);
    full[1] = b'a';
    send(&frame(b"ZTE1", 3, &[b"aa", b"b", &full, &padding, b"x"]), None);
    let larger = [b"aa".as_slice(), b"bbb", &full[..size - 1], &padding, b"x"];
    send(&frame(b"ZTE1", 3, &larger), None);
    full.push(b'x');
    send(&frame(b"ZTE1", 1, &[b"aa", b"b", &full]), None);
}
