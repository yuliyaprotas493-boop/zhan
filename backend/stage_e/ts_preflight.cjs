"use strict";

// Only these digest-pinned bytes are loaded as code. Project input arrives
// afterwards on stdin, without even the original filenames.
const fs = require("node:fs");
const path = require("node:path");
const compiler = path.resolve(__dirname, "../../node_modules/typescript/lib/typescript.js");
if (fs.realpathSync(compiler) !== compiler || !fs.statSync(compiler).isFile()) {
  throw Error("compiler unavailable");
}
const bytes = fs.readFileSync(compiler);
if (require("node:crypto").createHash("sha256").update(bytes).digest("hex")
    !== "3ae902c92cc44dace175c0e69e13a4b0899f6983c6121d76b9ab8dd5795e7675") {
  throw Error("unrecognized TypeScript build");
}
const api = { exports: {} };
const load = require("node:vm").compileFunction(bytes.toString("utf8"),
  ["module", "require", "__filename", "__dirname"], { filename: compiler });
load(api, name => {
  if (!require("node:module").isBuiltin(name)) throw Error("external module not allowed");
  return require(name);
}, compiler, path.dirname(compiler));
const ts = api.exports;
if (ts.version !== "5.9.3") throw Error("unexpected compiler version");

function inspect(ext, text) {
  const file = "unit." + ext;
  const sf = ts.createSourceFile(file, text, ts.ScriptTarget.Latest, true);
  const options = {
    noResolve: true, noLib: true, types: [], noEmit: true, allowJs: true,
    jsx: ts.JsxEmit.Preserve, target: ts.ScriptTarget.Latest,
  };
  const host = {
    getSourceFile: name => name === file ? sf : undefined,
    getDefaultLibFileName: () => "", getCurrentDirectory: () => "/",
    useCaseSensitiveFileNames: () => true, getCanonicalFileName: name => name,
    fileExists: () => false, readFile: () => undefined, getNewLine: () => "\n",
    writeFile: () => { throw Error("emit forbidden"); },
  };
  const program = ts.createProgram([file], options, host);
  const syntax = program.getSyntacticDiagnostics(sf);
  // Initialize declaration binding, including duplicate block-scoped names.
  // Never ask for semantic diagnostics or resolve any other source.
  const checker = program.getTypeChecker();
  const errors = [...syntax, ...sf.bindDiagnostics]
    .filter(d => d.category === ts.DiagnosticCategory.Error)
    .sort((a, b) => a.start - b.start || a.code - b.code);
  return { sf, errors, checker };
}

function diagnostics(ext, text) {
  const { sf, errors } = inspect(ext, text);
  return errors.slice(0, 4).map(d => {
    const pos = sf.getLineAndCharacterOfPosition(d.start);
    const message = ts.flattenDiagnosticMessageText(d.messageText, "\n");
    return { line: pos.line + 1, column: pos.character + 1, code: "TS" + d.code,
             message: message.length <= 512 ? message : message.slice(0, 511) + "…" };
  });
}

const input = JSON.parse(fs.readFileSync(0, "utf8"));
const result = [];
if (["--ui-appearance", "--ui-empty"].includes(process.argv[2])) {
  const units = input.map(([ext,text,links]) => ({...inspect(ext,text),links}));
  if (units.some(unit => unit.errors.length)) throw Error("input does not parse");
  const extract = process.argv[2] === "--ui-appearance"
    ? require("./ui_appearance.cjs") : require("./ui_empty.cjs");
  result.push(...extract(ts,units));
} else if (["--ui-program","--ui-textarea"].includes(process.argv[2])) {
  const units = input.map(([ext,text,links]) => ({...inspect(ext,text),links}));
  if (units.some(unit => unit.errors.length)) throw Error("input does not parse");
  const extractors = process.argv[2] === "--ui-textarea"
    ? [require("./ui_textarea.cjs")]
    : [require("./ui_regions.cjs"),require("./ui_focus.cjs")];
  for (const [index, {sf,checker}] of units.entries()) {
    if (!sf.fileName.endsWith("x")) continue;
    const emit = item => {
      if (result.length>=256) throw Error("too many interface actions");
      result.push({...item,index});
    };
    for (const extract of extractors) extract(ts,sf,checker,emit,units);
  }
} else if (["--ui-bindings", "--direct-bindings"].includes(process.argv[2])) {
  const direct = process.argv[2] === "--direct-bindings";
  const extractors = direct
    ? [require("./copy_binding.cjs"),require("./roving_binding.cjs")]
    : [require("./shortcut_binding.cjs"),require("./disclosure_binding.cjs")];
  for (const [index, unit] of input.entries()) {
    const parsed = inspect(...unit);
    if (parsed.errors.length) throw Error("input does not parse");
    const {sf,checker} = parsed;
    const emit = candidate => {
      if (result.length >= 256) throw Error("too many interface actions");
      result.push({...candidate,index});
    };
    for (const extract of extractors) extract(ts,sf,checker,emit);
    if (!direct) {
      const groups = require("./group_summary.cjs");
      const rows = require("./row_binding.cjs");
      groups(ts, () => parsed, [unit], binding => rows(ts,sf,checker,emit,binding));
    }
  }
} else if (process.argv[2] === "--choice-state") {
  result.push(...require("./choice_state.cjs")(ts, inspect, input));
} else if (process.argv[2] === "--group-summary") {
  result.push(...require("./group_summary.cjs")(ts, inspect, input));
} else if (process.argv[2] === "--back-link") {
  result.push(...require("./back_link.cjs")(ts, inspect, input));
} else if (process.argv[2] === "--scope-guard") {
  result.push(...require("./scope_guard.cjs")(ts, inspect, input));
} else if (process.argv[2] === "--discard") {
  result.push(...require("./discard_map.cjs")(ts, inspect, input));
} else if (process.argv[2] === "--forms") {
  result.push(...require("./form_map.cjs")(ts, inspect, input));
} else if (process.argv[2] === "--edit-targets") {
  result.push(...require("./edit_transition.cjs")(ts, inspect, input));
} else if (process.argv[2] === "--edit-spans") {
  result.push(...require("./edit_spans.cjs")(ts, inspect, input));
} else if (process.argv[2] === "--ui-context") {
  result.push(...require("./ui_context.cjs")(ts, inspect, input));
} else if (process.argv[2] === "--actions") {
  result.push(...require("./action_map.cjs")(ts, inspect, input));
} else if (process.argv[2] === "--list-structures") {
  result.push(...require("./list_structure.cjs")(ts, inspect, input));
} else {
  for (const [index, [ext, text]] of input.entries()) {
    for (const item of diagnostics(ext, text)) {
      result.push({ index, ...item });
      if (result.length === 4) break;
    }
    if (result.length === 4) break;
  }
}
process.stdout.write(JSON.stringify(result));
