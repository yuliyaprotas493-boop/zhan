import assert from "node:assert/strict"
import test from "node:test"
import {loadWebTestModule} from "./load-web-test-module.mjs"

const {filterDirectory} = await loadWebTestModule("../src/stage-e-genui/v9/membersClient.ts")
const directory = {
  development: true,
  seats: [{id: "seat", name: "核验席", holder: "a", incumbent: "乙", founderName: "丙"}],
  bots: [{id: "bot", name: "核验员", purpose: "复查", status: "candidate"}],
  operators: [
    {id: "a", name: "核验员", receipts: 2},
    {id: "b", name: "汇总[1]"},
    {id: "c", name: "核验员", receipts: 0},
  ],
  principles: ["核对事实"],
}

test("跨组保留原顺序、同名身份、任职和回执，清空还原原名册", () => {
  const original = structuredClone(directory)
  const matches = filterDirectory(directory, "　核验 ")
  assert.deepEqual(matches, {...directory, operators: [directory.operators[0], directory.operators[2]]})
  assert.deepEqual(filterDirectory(directory, ""), original)
  assert.deepEqual(filterDirectory(directory, "  "), original)
})

test("只匹配姓名中的连续原文，不匹配编号、备注、姓名以外的任职信息或正则", () => {
  for (const word of ["seat", "乙", "丙", "复查", "candidate", "2", "核对", "核员", ".*"]) {
    const {seats, bots, operators} = filterDirectory(directory, word)
    assert.deepEqual([...seats, ...bots, ...operators], [], word)
  }
  assert.deepEqual(filterDirectory(directory, "[1]").operators, [directory.operators[1]])
})

test("重载后只用新目录中的身份与姓名", () => {
  const refreshed = {...directory, operators: [{id: "c", name: "新成员"}]}
  assert.deepEqual(filterDirectory(refreshed, "核验员").operators, [])
  assert.deepEqual(filterDirectory(refreshed, "新成员").operators, refreshed.operators)
})
