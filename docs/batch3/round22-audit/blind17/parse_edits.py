"""Reconstruct each received edit against the original. Parse only, never run suggestions."""
from pathlib import Path
import json
import re
import subprocess
import sys

from sealed33 import inspect, pa, replay_stop

JS = r"""
const ts = require(process.argv[1]);
const input = JSON.parse(require("fs").readFileSync(0, "utf8"));
console.log("TypeScript", ts.version);
const opts = {noEmit:true, noLib:true, noResolve:true, jsx:ts.JsxEmit.ReactJSX, target:ts.ScriptTarget.Latest};
const host = ts.createCompilerHost(opts);
host.getSourceFile = (name, level) => Object.hasOwn(input, name)
    ? ts.createSourceFile(name, input[name], level, true) : undefined;
const program = ts.createProgram(Object.keys(input), opts, host);
const errors = [...program.getSyntacticDiagnostics(), ...program.getSemanticDiagnostics().filter(d=>d.code===2451)];
for (const d of errors) {
    const p = d.file.getLineAndCharacterOfPosition(d.start);
    console.log(d.file.fileName, p.line+1, p.character+1, "TS"+d.code,
                ts.flattenDiagnosticMessageText(d.messageText, " "));
}
console.log("Syntax or block redeclaration diagnostics", errors.length);
"""
if not __debug__:
    raise SystemExit("assertions required")
r = inspect("17", Path(sys.argv[1]).resolve(strict=True), sys.argv[2])
replay_stop(r)
from stage_e.offline_inference import decode

for call in r.calls:
    req = pa.parse(r.rec("context", call["context"])["text"])
    if "edits" not in req["schema"]["properties"]:
        continue
    key = pa.read(r.folder / call["unit"] / "bound.json")["key"]
    receipt = pa.raw(r.pr / "units" / pa.digest(key) / "runtime/receipts" / (key["invocation_id"] + ".json"))
    assert pa.sha(receipt) == call["sha256"]
    anchors = {}
    for line in req["prompt"].splitlines():
        if found := re.match(r"文件(\d+) · ", line):
            filename = sorted(r.files)[int(found[1]) - 1]
        elif found := re.fullmatch(r"(L\d+)\|(.*)", line):
            anchors[found[1]] = filename, found[2]
    updates, touched = {}, set()
    overlap = False
    for edit in decode(pa.parse(receipt)["raw"])["edits"]:
        name, original = anchors[edit["line"]]
        rows = updates.setdefault(name, r.files[name].decode().splitlines())
        pos, = [i for i, row in enumerate(r.files[name].decode().splitlines()) if row == original]
        print(call["unit"], edit["line"], name, pos + 1, edit["action"], repr(original), flush=True)
        if (name, pos) in touched:
            print("Overlapping source line. No valid reconstruction or compilation.", flush=True)
            overlap = True
            break
        touched.add((name, pos))
        code = edit["code"].strip("\n")
        if not code.startswith((" ", "\t")):
            code = original[:len(original)-len(original.lstrip())] + code
        rows[pos] = {"replace": code, "before": code + "\n" + original,
                     "after": original + "\n" + code}[edit["action"]]
    if overlap:
        continue
    payload = {name: "\n".join(rows) + "\n" for name, rows in updates.items()}
    subprocess.run(["node", "-e", JS, str(Path(sys.argv[3]).resolve(strict=True))],
                   text=True, input=json.dumps(payload), check=True)
