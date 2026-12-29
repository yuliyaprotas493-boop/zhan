/** Picker behavior only. No network, storage, or workbench session. */
import type { DevelopmentScope } from "../development";
import type { PersonalIntake, PersonalPreview } from "../personalIntake";
import { issueSelection, readSelection } from "./personalSelection.ts";

const scope: DevelopmentScope = {
  commissioned: true, orders: 2, calls: 0, model: "受托工程作者", sources: 5, files: 3,
};
const current: PersonalPreview = {
  ref: "selection", preview: "version", text: "保留换行\n也保留空格　", revised: true,
  project: "测试项目", engineer: "作者", reviewer: "独审", paths: ["1","2","3","4","5"], sources: 5, files: 3, limit: 2, remaining: 1,
};
const goal = "g-1234567890";
let item = current;
let writes = 0;
let finish: (goal: string) => void;
const client: PersonalIntake = {
  async list() { throw new Error("不应自动列出标题"); },
  async preview(ref) {
    if (ref !== current.ref) throw new Error("不应读取其他想法");
    return item;
  },
  async submit(selection) {
    writes++;
    if (selection !== current) throw new Error("交办必须沿用预览");
    return new Promise<string>(resolve => { finish = resolve; });
  },
};

function check(ok: boolean) {
  if (!ok) throw new Error("预览、工单关联或交办次数与预期不符");
}

const read = (order?: true | string) => readSelection(client, scope, current.ref, order);
const preview = await read();
check(preview.kind === "preview" && preview.item === current);
check((await read(true)).kind === "unconfirmed");
check((await read(goal)).kind === "unconfirmed");
for (item of [{...current, ref: "other"}, {...current, limit: 1}, {...current, files: 1}])
  check((await read()).kind === "unavailable");
item = {...current, goalId: goal, changedSinceOrder: true};
const existing = await read(goal);
check(existing.kind === "preview" && existing.item.changedSinceOrder === true);
check((await read("g-1111111111")).kind === "unavailable");
check((await issueSelection(client, scope, item)).kind === "unavailable");
check((await issueSelection(client, undefined, current)).kind === "unavailable");
check((await issueSelection(client, scope, {...current, remaining: 0})).kind === "unavailable");
check(writes === 0);

item = current;
const request = issueSelection(client, scope, item);
check((await issueSelection(client, scope, item)).kind === "unconfirmed");
check((await read()).kind === "unconfirmed" && writes === 1);
finish(goal);
const result = await request;
check(result.kind === "linked" && result.goal === goal);
client.submit = async () => { writes++; throw new Error("连接中断"); };
check((await issueSelection(client, scope, current)).kind === "unconfirmed");
check((await read(true)).kind === "unconfirmed");
item = {...current, goalId: goal};
const restored = await read(true);
check(restored.kind === "preview" && restored.item.goalId === goal && writes === 2);
console.log("PASS 选择匹配、原单、额度、重复点击和只读恢复");
