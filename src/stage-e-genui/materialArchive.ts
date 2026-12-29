/** Standalone quote inputs, without a decision, review record or permission. */
import { materials, type Inputs } from "./whatIf.ts";

// ZIP CRC-32 (reflected polynomial). At most 33 small JSON files.
function crc32(bytes: Uint8Array): number {
  let crc = 0xffffffff;
  for (const value of bytes) {
    crc ^= value;
    for (let i = 0; i < 8; i++) crc = (crc >>> 1) ^ (crc & 1 ? 0xedb88320 : 0);
  }
  return (crc ^ 0xffffffff) >>> 0;
}

export function archive(input: Inputs): Blob {
  const files = Object.entries(materials(input));
  const encoder = new TextEncoder();
  const local: BlobPart[] = [], directory: BlobPart[] = [];
  let offset = 0, directorySize = 0;
  for (const [index, [name, text]] of files.entries()) {
    const expected = index === 0 ? "预算.json" : "方案" + String(index).padStart(2, "0") + ".json";
    const path = encoder.encode(name);
    const data = encoder.encode(text);
    if (name !== expected || index > 32 || data.length > 8192) {
      throw new Error("报价文件名、数量或大小不符合要求，请核对材料。");
    }

    // ZIP32, no compression, extra fields, encryption or data descriptors.
    const header = new Uint8Array(30);
    const entry = new DataView(header.buffer);
    entry.setUint32(0, 0x04034b50, true);
    entry.setUint16(4, 20, true);
    entry.setUint16(6, 0x0800, true); // UTF-8
    entry.setUint16(12, 0x0021, true); // fixed DOS date 1980-01-01
    entry.setUint32(14, crc32(data), true);
    entry.setUint32(18, data.length, true);
    entry.setUint32(22, data.length, true);
    entry.setUint16(26, path.length, true);
    local.push(header, path, data);

    const record = new Uint8Array(46);
    const central = new DataView(record.buffer);
    central.setUint32(0, 0x02014b50, true);
    central.setUint16(4, 0x0314, true); // Unix, ZIP 2.0
    record.set(header.subarray(4), 6); // version through extra field length
    central.setUint32(38, 0o100600 << 16, true);
    central.setUint32(42, offset, true);
    directory.push(record, path);
    offset += header.length + path.length + data.length;
    directorySize += record.length + path.length;
  }
  const end = new DataView(new ArrayBuffer(22));
  end.setUint32(0, 0x06054b50, true);
  end.setUint16(8, files.length, true);
  end.setUint16(10, files.length, true);
  end.setUint32(12, directorySize, true);
  end.setUint32(16, offset, true);
  return new Blob([...local, ...directory, end], { type: "application/zip" });
}

/** Reopen only an exact output of archive(). Never extract paths or decompress user data. */
export async function reopen(file: Blob): Promise<Inputs> {
  const fail = () => new Error("请使用本页下载的完整报价 ZIP 原件。重新打包或修改过的文件无法载入。");
  if (!file.size || file.size > 280000) throw fail();
  const bytes = new Uint8Array(await file.arrayBuffer());
  const cursor = new DataView(bytes.buffer);
  const utf8 = new TextDecoder("utf-8", {fatal:true});
  try {
    let at = 0;
    const read = () => {
      if (cursor.getUint32(at, true) !== 0x04034b50 || cursor.getUint16(at+8, true)) throw fail();
      const count = cursor.getUint32(at+18, true);
      const start = at + 30 + cursor.getUint16(at+26, true);
      if (count > 8192 || start+count > bytes.length) throw fail();
      at = start + count;
      return JSON.parse(utf8.decode(bytes.subarray(start, at)));
    };
    const limits = read();
    const input: Inputs = {min:String(limits.最短月数), max:String(limits.最长月数),
      budget:limits.总预算元, entries:[]};
    while (cursor.getUint32(at, true) === 0x04034b50 && input.entries.length < 32) {
      const r = read();
      input.entries.push({name:r.方案, source:r.依据, upfront:r.一次性元, monthly:r.每月元, exit:r.退出元});
    }
    // Reuse the sole parser for amounts, labels, units and counts. Rebuilding also
    // checks all paths, duplicate/extra fields, checksums, versions and trailing bytes.
    const canonical = new Uint8Array(await archive(input).arrayBuffer());
    if (canonical.length !== bytes.length || canonical.some((v, i) => v !== bytes[i])) throw fail();
    return input;
  } catch {
    throw fail();
  }
}
