//! Expand only structural whitespace in compact UTF-8 produced by json.dumps.
//! Never parse numbers, change escapes, reorder keys, or evaluate input.
use std::slice;

struct Sink<'a> {
    bytes: &'a mut [u8],
    used: usize,
}

impl Sink<'_> {
    fn put(&mut self, byte: u8) -> Option<()> {
        *self.bytes.get_mut(self.used)? = byte;
        self.used += 1;
        Some(())
    }

    fn newline(&mut self, depth: usize) -> Option<()> {
        self.put(b'\n')?;
        let end = self.used.checked_add(depth)?;
        self.bytes.get_mut(self.used..end)?.fill(b' ');
        self.used = end;
        Some(())
    }
}

fn format(input: &[u8], output: &mut [u8]) -> Option<usize> {
    let mut out = Sink {
        bytes: output,
        used: 0,
    };
    let (mut quoted, mut escape, mut depth) = (false, false, 0usize);
    let mut previous = 0;
    for &ch in input {
        if quoted {
            out.put(ch)?;
            if escape {
                escape = false;
            } else if ch == b'\\' {
                escape = true;
            } else if ch == b'"' {
                quoted = false;
            }
        } else {
            if matches!(ch, b'}' | b']') {
                depth = depth.checked_sub(1)?;
                if !matches!(previous, b'{' | b'[') {
                    out.newline(depth)?;
                }
            } else if matches!(previous, b'{' | b'[' | b',') {
                out.newline(depth)?;
            }
            out.put(ch)?;
            match ch {
                b'{' | b'[' => depth += 1,
                b':' => out.put(b' ')?,
                b'"' => quoted = true,
                _ => (),
            }
        }
        previous = ch;
    }
    (depth == 0 && !quoted).then_some(out.used)
}

/// # Safety
/// Caller supplies live, disjoint input and output slices of the given lengths
/// for this call only. Zero means the caller must use its original encoder.
#[no_mangle]
pub unsafe extern "C" fn indent_one(
    src: *const u8,
    len: usize,
    dst: *mut u8,
    capacity: usize,
) -> usize {
    if len > isize::MAX as usize || capacity > isize::MAX as usize || src.is_null() || dst.is_null()
    {
        return 0;
    }
    let input = unsafe { slice::from_raw_parts(src, len) };
    let output = unsafe { slice::from_raw_parts_mut(dst, capacity) };
    format(input, output).unwrap_or(0)
}

#[test]
fn bounded_output() {
    let mut buf = [0u8; 64];
    assert_eq!(format(b"[1,2]", &mut buf[..3]), None);
    assert_eq!(format(b"]", &mut buf), None);
    assert_eq!(format(b"[", &mut buf), None);
    let n = format(br#"{"x":[{},[]]}"#, &mut buf).unwrap();
    assert_eq!(&buf[..n], b"{\n \"x\": [\n  {},\n  []\n ]\n}");
}
