/** Run with Node 24. Only fixed JSON filenames may appear, even for path-like labels. */
import { archive, reopen } from "./materialArchive.ts";
import { materials, type Inputs } from "./whatIf.ts";

function check(value: boolean) {
  if (!value) throw new Error("ZIP output mismatch");
}

const input: Inputs = { min: "1", max: "120", budget: "0.29", entries: [
  { name: "../演练😀", source: "练习单甲", upfront: "0", monthly: "0.01", exit: "0.28" },
  { name: "a\\b", source: "练习单乙", upfront: "999999999.99", monthly: "0", exit: "0" },
] };
const before = JSON.stringify(input);
const output = archive(input);
check(output.type === "application/zip");
const bytes = new Uint8Array(await output.arrayBuffer());
const second = new Uint8Array(await archive(input).arrayBuffer());
check(second.length === bytes.length && second.every((value, i) => bytes[i] === value));
check(JSON.stringify(input) === before);
const decoder = new TextDecoder("utf-8", { fatal: true });
const view = new DataView(bytes.buffer);
const u32 = (offset: number) => view.getUint32(offset, true);
const u16 = (offset: number) => view.getUint16(offset, true);
const files = materials(input);
let offset = 0;
for (const path of ["预算.json", "方案01.json", "方案02.json"]) {
  check(u32(offset) === 0x04034b50 && u16(offset + 6) === 0x0800 && u16(offset + 8) === 0);
  const body = offset + 30 + u16(offset + 26);
  check(decoder.decode(bytes.slice(offset + 30, body)) === path);
  offset = body + u32(offset + 18);
  check(decoder.decode(bytes.slice(body, offset)) === files[path]);
}
check(u32(offset) === 0x02014b50 && u32(bytes.length - 22) === 0x06054b50);
check(u16(bytes.length - 12) === 3 && u32(bytes.length - 6) === offset);
let reason = "";
try {
  archive({ ...input, entries: [input.entries[0], input.entries[0]] });
} catch (error) {
  if (!(error instanceof Error)) throw error;
  reason = error.message;
}
check(reason.includes("第 2 行"));
console.log("PASS deterministic ZIP, UTF-8, flat filenames, exact contents and invalid materials");
check(JSON.stringify(materials(await reopen(output))) === JSON.stringify(files));
const full = {...input, entries:Array.from({length:32}, (_,i) => ({...input.entries[0],
  name:"𝟧".repeat(46)+i, source:"😀".repeat(120)}))};
check(JSON.stringify(materials(await reopen(archive(full)))) === JSON.stringify(materials(full)));
const refused = async (file: Blob) => {
  try { await reopen(file); }
  catch (e) { if (e instanceof Error && e.message.includes("ZIP")) return; }
  throw new Error("Rejected file was accepted or gave no guidance.");
};
for (let i=0; i<bytes.length; i++) {
  const copy = bytes.slice();
  copy[i] ^= 1;
  await refused(new Blob([copy]));
}
for (const bad of [new Blob(), output.slice(1), output.slice(0,-1), new Blob([output, " "]),
      new Blob([new Uint8Array(280001)])]) await refused(bad);
console.log("PASS resume 2/32 quotes,", bytes.length, "single-byte changes and 5 framing errors refused");
