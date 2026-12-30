// Stage E · 用前端同源校验器校验模型输出的 stage-e.genui/1 声明（stdin JSON → stdout JSON）。
import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const root = resolve(import.meta.dirname, "..");
const out = mkdtempSync(join(root, "node_modules/.stage-e-validate-"));
try {
  execFileSync(join(root, "node_modules/.bin/rolldown"), [join(root, "src/stage-e-genui/validate.ts"), "--format", "esm", "--platform", "node", "--file", join(out, "lib.mjs")], { stdio: "pipe" });
  const lib = await import(pathToFileURL(join(out, "lib.mjs")).href);
  const input = JSON.parse(readFileSync(0, "utf8"));
  const r = lib.validateSurface(input.decl, { actionIds: new Set(input.actionIds ?? []), facts: input.facts ?? {}, checkFreshness: false });
  process.stdout.write(JSON.stringify(r.ok ? { ok: true, warnings: r.warnings ?? [] } : { ok: false, issues: r.issues ?? [] }));
} finally {
  rmSync(out, { recursive: true, force: true });
}
