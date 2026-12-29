"""Open the browser Blob bytes in memory with Python's zipfile, without disk extraction."""
from base64 import b64decode
from io import BytesIO
import json
import subprocess
from zipfile import BadZipFile, ZIP_STORED, ZipFile
from zlib import crc32

from check import ROOT, cases, evaluate, original, parse

NODE = """
import { readFileSync } from "node:fs";
import { materials, evaluate } from "./src/stage-e-genui/whatIf.ts";
import { archive } from "./src/stage-e-genui/materialArchive.ts";
for (const input of JSON.parse(readFileSync(0, "utf8"))) {
  const bytes = Buffer.from(await archive(input).arrayBuffer());
  console.log(JSON.stringify([bytes.toString("base64"), materials(input), evaluate(input)]));
}
"""


def check_zip(blob, files, expected):
    with ZipFile(BytesIO(blob)) as archive:
        if archive.namelist() != list(expected) or archive.comment or archive.testzip() is not None:
            raise ValueError("ZIP directory or CRC mismatch")
        unpacked = {}
        for item in archive.infolist():
            name = item.filename
            raw = archive.read(item)
            if (item.is_dir() or item.compress_type != ZIP_STORED or item.flag_bits != 0x800
                    or item.file_size != item.compress_size or item.external_attr >> 16 != 0o100600
                    or item.extra or item.comment or item.date_time != (1980, 1, 1, 0, 0, 0)
                    or item.CRC != crc32(raw) or raw != files[name].encode()
                    or json.loads(raw) != expected[name]):
                raise ValueError("Unexpected member data or metadata")
            unpacked[name] = raw
        return evaluate(parse(unpacked))


def run():
    batch = list(cases())
    rows = subprocess.check_output(["node", "--input-type=module", "-e", NODE], cwd=ROOT,
                                    input=json.dumps(batch).encode()).splitlines()
    for i, (inputs, raw) in enumerate(zip(batch, rows, strict=True)):
        encoded, files, estimate = json.loads(raw)
        blob = b64decode(encoded, validate=True)
        if check_zip(blob, files, original(inputs)) != estimate:
            raise ValueError(f"Backend calculation mismatch #{i}")
        if i == 0:
            changed = bytearray(blob)
            changed[blob.index(files["预算.json"].encode())] ^= 1
            with ZipFile(BytesIO(changed)) as damaged:
                try:
                    damaged.read("预算.json")
                except BadZipFile as err:
                    if "CRC" not in str(err):
                        raise
                else:
                    raise ValueError("Damaged ZIP unexpectedly readable")
    print(f"PASS {len(rows)} ZIPs: exact bytes, names, UTF-8, CRC, stored data, backend parse and totals")
    print("PASS one-byte alteration rejected by zipfile CRC")


if __name__ == "__main__":
    run()
