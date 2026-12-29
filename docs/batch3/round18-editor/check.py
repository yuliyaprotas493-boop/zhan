"""Compare the offline editor against stage_e.costs on reproducible in-memory data."""
import json
from pathlib import Path
from random import Random
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))
from stage_e.costs import parse, evaluate

NODE = """
import { readFileSync } from "node:fs";
import { materials, evaluate, fromReport } from "./src/stage-e-genui/whatIf.ts";
const cases = JSON.parse(readFileSync(0, "utf8"));
for (const input of cases) {
  const estimate = evaluate(input);
  const copy = evaluate(fromReport(estimate));
  if (JSON.stringify(copy) !== JSON.stringify(estimate)) throw new Error("roundtrip");
  console.log(JSON.stringify([estimate, materials(input)]));
}
"""


def amount(fen):
    return f"{fen // 100}.{fen % 100:02d}"


def cases():
    rng = Random(1801)
    for i in range(512):
        lo = rng.randint(1, 120)
        hi = rng.randint(lo, 120)
        if i % 5 == 0:
            lo, hi = 1, 120
        quotes = []
        n = 32 if i % 8 == 0 else rng.randint(2, 12)
        for j in range(n):
            name = ["方案", "ä", "😀", "\ufffd"][j % 4] + str(j)
            rates = [rng.randint(0, 90000), rng.randint(0, 9600), rng.randint(0, 2000)]
            if i % 13 == 0:
                rates = [j * 300, (n - j) * 10, 0]  # all equal at month 30
            if i % 17 == 0:
                rates = [0] * 3
            if i % 19 == 0:
                rates = [99999999999] * 3
            upfront, monthly, fee = map(amount, rates)
            quotes.append(dict(name=name, source='引号 " 与反斜线 \\', upfront=upfront, monthly=monthly, exit=fee))
        rng.shuffle(quotes)
        yield dict(min=str(lo), max=str(hi), budget=amount(rng.randint(0, 400000)), entries=quotes)


def original(input):
    docs = {"预算.json": {"最短月数": int(input["min"]), "最长月数": int(input["max"]), "总预算元": input["budget"]}}
    for i, row in enumerate(input["entries"], 1):
        docs[f"方案{i:02}.json"] = {"方案": row["name"], "依据": row["source"], "一次性元": row["upfront"],
                                  "每月元": row["monthly"], "退出元": row["exit"]}
    return docs


def run():
    batch = list(cases())
    rows = subprocess.check_output(["node", "--input-type=module", "-e", NODE], cwd=ROOT,
                                    input=json.dumps(batch).encode()).splitlines()
    for i, (inputs, raw) in enumerate(zip(batch, rows, strict=True)):
        estimate, output = json.loads(raw)
        if original(inputs) != {name: json.loads(text) for name, text in output.items()}:
            raise ValueError(f"材料不符 #{i}")
        actual = evaluate(parse({name: text.encode() for name, text in output.items()}))
        if actual != estimate:
            raise ValueError(f"计算不符 #{i}")
    print(f"PASS {len(batch)} cross-checks for exported materials, backend costs and editable roundtrips")


if __name__ == "__main__":
    run()
