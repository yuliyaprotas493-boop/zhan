/** Run with Node 24. Read only public round 17 evidence. Mutate copies in memory. */
import { verifyQuotes } from "./quoteProof.ts";

const fs = await import("node:" + "fs");
const root = new URL("../../docs/batch3/round17/evidence/", import.meta.url);
const files: Record<string, string> = {};
function load(name: string) {
  files[name] = fs.readFileSync(new URL(name, root), name.endsWith(".sig") ? "base64" : "utf8");
}
for (const name of ["goal", "budget", "packet", "upgrade-manifest", "upgrade-report", "browser/COSTS"]) {
  load(name + ".json");
}
for (const dir of ["review", "input", "receipts"]) {
  for (const file of fs.readdirSync(new URL(dir + "/", root))) {
    if (/\.(json|sig)$/.test(file)) load(dir + "/" + file);
  }
}

let refused = 0;
async function reject(sample: Record<string, string>, reason = "") {
  try {
    await verifyQuotes(sample);
  } catch (error) {
    if (error instanceof Error && /[\u4E00-\u9FFF]/.test(error.message) && error.message.includes(reason) &&
        !/workspace|\.json|\.sig|\/private/.test(error.message)) {
      refused++;
      return;
    }
    throw error;
  }
  throw new Error("Expected rejection for damaged or unsupported proof");
}

const paths = Object.keys(files);
const result = await verifyQuotes(Object.freeze(files));
if (paths.length !== 34 || result.approvals !== 9 || result.receipts !== 5 || result.goalId !== "g-121a0e3192" ||
    result.fingerprint !== "7bd2f889534e338534432496a4e8c385103f7057dfc49f91b57bab529df6997b" ||
    result.reportSha256 !== "3882281eb0912455dfa9bf44ea717d7f8fd0c859069c31bb20e12368526b8e5f") {
  throw new Error("Wrong proof summary");
}
for (const path of paths) {
  const copy = {...files};
  delete copy[path];
  await reject(copy);
  const raw = files[path];
  // Keep the altered signature well-formed. A JSON trailing space preserves every parsed value.
  const damaged = path.endsWith(".sig") ? (raw[0] === "A" ? "B" : "A") + raw.slice(1) : raw + " ";
  await reject({...files, [path]: damaged}, path.endsWith(".sig") ? "独审签名" : "");
}
const [first, second] = paths.filter(p => p.endsWith(".sig"));
await reject({...files, [first]:files[second], [second]:files[first]}, "独审签名");
await reject({...files, [first]:files[first].slice(1)});
await reject({...files, "review/extra.sig":files[first]});
await reject({...files, "input/租用.json":files["input/租用.json"].replace('"500"', '"100"')}, "总价");
await reject({...files, "browser/COSTS.json":files["browser/COSTS.json"].replace("500000", "500001")}, "总价");

const descriptor = Object.getOwnPropertyDescriptor(globalThis, "crypto")!;
try {
  const digest = crypto.subtle.digest.bind(crypto.subtle);
  const importKey = () => { throw new DOMException("unavailable", "NotSupportedError"); };
  Object.defineProperty(globalThis, "crypto", {configurable:true, value:{subtle:{digest, importKey}}});
  await reject(files, "不支持");
  Object.defineProperty(globalThis, "crypto", {configurable:true, value:undefined});
  await reject(files, "不支持");
} finally {
  Object.defineProperty(globalThis, "crypto", descriptor);
}
console.log("PASS", result.approvals, "Ed25519 approvals,", result.receipts, "settled receipts,", refused, "rejections");
