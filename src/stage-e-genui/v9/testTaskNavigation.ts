import { filterTasks, taskRow, taskSteps } from "./taskNavigation.ts";
import type { V9Task } from "./types";

function check(condition: boolean, label: string) {
  if (!condition) throw new Error(label);
}
const first: V9Task = {
  id: "live-ws-first", remoteId: "first", title: "查重方案 A", status: "doing",
  backendStatus: "running", summary: "已接单",
};
const second: V9Task = { ...first, id: "live-ws-second", remoteId: "second", backendStatus: "paused" };
const current = {
  id: "first", statusLabel: "执行中", paused: false, executionFacts: {owner: "internal-member"},
  projectDelivery: { verified: false, accepted: false, rehearsal: false,
    participants: [{ id: "internal-member", name: "小绽", receipts: 1 }] },
};
const rows = [taskRow(first, false, current), taskRow(second, false, current)];
check(rows[0].owner === "小绽" && rows[1].owner === "", "同名任务不共用负责人");
check(taskRow(first, false, { ...current, projectDelivery: undefined }).owner === "", "不显示内部编号");
check(taskRow(first, false, { ...current, executionFacts: { owner: "执行者待核" } }).owner === "", "无回执不能推断负责人");
check(rows[1].queue === "已暂停" && rows[1].section === "未完成", "暂停不等于结束");
check(taskRow({ ...first, backendStatus: "completed" }, true).section === "交付核对", "已执行不意味着签收");
check(taskRow({ ...first, backendStatus: "blocked" }, false).section === "已结束", "保留已停止任务");
check(taskRow({ ...first, backendStatus: "needs_reconcile" }, false).queue === "待核对", "结果不明");
for (const statusLabel of ["独审结果未知","独审证据不足","独审答复超长","独审材料需核对"])
  check(taskRow({ ...first, backendStatus:"running", statusLabel }, true).queue === "待核对", statusLabel);
for (const statusLabel of ["等待独审结果","等待独审回执","等待整包复核回执","等待补证审阅回执","独审方已接件，等待实测"])
  check(taskRow({ ...first, backendStatus:"running", statusLabel }, true).queue === "等待审核", statusLabel);
check(taskRow({ ...first, backendStatus: undefined }, false).queue === "状态待确认", "不能从 doing 猜排队状态");
check(taskRow(first, false, { ...current, statusLabel: "等待本机算力" }).queue === "排队中", "按明示排队状态分组");
const criteria = { query: "方 案a", owner: "小绽", status: "办理中" };
check(filterTasks(rows, criteria, "公文")[0].task === first, "组合查找");
check(filterTasks(rows, { ...criteria, query: "公文", owner: "", status: "" }, "公文").length === 2, "按当前项目查找");
check(filterTasks(rows, { ...criteria, owner: "姓名待核", status: "已暂停" }, "")[0].task === second, "缺少负责人");
check(!filterTasks(rows, { ...criteria, owner: "", query: "internal-member" }, "").length, "不通过搜索泄漏内部编号");

const steps = taskSteps([
  { id: "a", purpose: "项目材料处理 hash", state: "done", dependsOn: [] },
  { id: "b", purpose: "项目材料处理 hash", state: "running", dependsOn: [] },
  { id: "c", purpose: "项目材料处理 index", state: "pending", dependsOn: ["a", "b", "a", "absent"] },
  { id: "d", purpose: "/workspace/a.txt  进行核对 rc=1", state: "unknown" },
]);
check(steps.length === 4 && steps[0].status === "已完成" && steps[1].status === "执行中", "可信步骤状态");
check(steps[0].title === "核验第 1 份文件" && steps[2].title === "生成汇总结果", "步骤名称");
check(steps[2].upstream.join() === "0,1" && steps[2].missing === 1, "多前置去重和未登记项");
check(steps[0].downstream.join() === "2" && steps[1].downstream.join() === "2", "反向定位");
check(steps[0].reported && !steps[3].reported && steps[3].title === "进行核对", "未提供和空依赖有别");
const ambiguous = taskSteps([{id:"a"}, {id:"a"}, {id:"c", dependsOn:["a","c"]}]);
check(!ambiguous[2].upstream.length && ambiguous[2].missing === 2, "重复编号或自引用不跳转");
check(!taskSteps(null).length && !taskSteps([]).length, "没有步骤不编排");
console.log("任务清单、队列、组合筛选、负责人隔离、依赖关系和缺失字段校验通过。");
