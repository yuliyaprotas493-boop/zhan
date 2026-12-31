// Protected sources as integrated on dev/v9-space-restoration. See v9/AGENTS.md.
import {readFileSync} from "node:fs";
import {createHash} from "node:crypto";
import {resolve} from "node:path";

const protectedFiles = {
  "UI_PRINCIPLES.md": "0dc1d04e52b12b02a00aedeccf2adf05f051356006be482cef7bea20b91a31f8",
  "DecisionBody.tsx": "94bf254599ec016182bbe691d360934167ca6b7bb8b9a961a570f8b44d1e0ade",
  "styles/prototype-v9.css": "b15710681f6391047eaefa7e23dedaa77343841d18a4ce4917a2ce67380f03d9",
  "AiBook.tsx": "5c71c9ada21c4f33d33420f73e4ce415189eb8ed7b77cbdfaaa673abde30e08d",
  "ShellChrome.tsx": "075c736847866da108da30a6978fe0f1bd22aafaa0c2716749652c1840c1b710"
};
for (const [name, expected] of Object.entries(protectedFiles)) {
  let source=readFileSync(resolve("src/stage-e-genui/v9",name),"utf8").replaceAll("\r\n","\n");
  if(name==="ShellChrome.tsx") source=source.slice(source.indexOf("{/* Bottom-left"),source.indexOf("{/* Quick Input Sheet"));
  if(createHash("sha256").update(source).digest("hex")!==expected)
    throw new Error("V9 受保护界面发生变化，请核对用户批准范围并阅读 v9/AGENTS.md · "+name);
}
