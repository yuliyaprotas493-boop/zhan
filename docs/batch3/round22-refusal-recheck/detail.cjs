// Render the actual V9 components in memory. Only load the repository's own sources.
const fs = require("node:fs");
const path = require("node:path");
const ts = require("typescript");
const React = require("react");
const {renderToStaticMarkup} = require("react-dom/server");
const root = path.resolve(__dirname, "../../../src/stage-e-genui");
require.extensions[".css"] = () => {};
require.extensions[".ts"] = require.extensions[".tsx"] = (module, fileName) => {
  if (!fileName.startsWith(root + path.sep)) throw Error("unexpected source");
  const options = {module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX};
  module._compile(ts.transpileModule(fs.readFileSync(fileName,"utf8"), {compilerOptions:options,fileName}).outputText, fileName);
};
const {adaptFactsToV9} = require(root+"/v9/adapters");
const {DetailSheet} = require(root+"/v9/DetailSheet");
const {workspaces,view} = JSON.parse(fs.readFileSync(0,"utf8"));
const adapted = adaptFactsToV9({connection:{state:"connected"},workspaces},view);
const activeSheetTask = adapted.tasks.find(t => t.remoteId === view.id);
const m = {mode:"sheet", sheetTarget:{kind:"task",id:activeSheetTask.id}, view, adapted, activeSheetTask};
const html = renderToStaticMarkup(React.createElement(DetailSheet,{m}));
console.log(JSON.stringify([activeSheetTask.summary, html.replace(/<[^>]+>/g," ").replace(/\s+/g," ").trim()]));
