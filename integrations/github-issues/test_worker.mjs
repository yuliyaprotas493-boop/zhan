import test from "node:test";
import assert from "node:assert/strict";
import {createHmac, randomBytes} from "node:crypto";
import worker from "./worker.mjs";

const secret = randomBytes(32).toString("hex");
const repo = "Example/repo";
const route = "/github/issues";
const sign = bytes => "sha256=" + createHmac("sha256", secret).update(bytes).digest("hex");
const opened = {
  action: "opened", repository: {full_name: repo},
  issue: {id: 42, number: 17, created_at: new Date().toISOString(),
    title: "复核 🌻", body: 'line\r\n"two"\\', html_url: "https://github.com/Example/repo/issues/17"}
};
const source = " \r\n" + JSON.stringify(opened, null, 2).replace("two", "\\u0074wo") + "\n";

async function post({raw = source, path = route, headers, env, method = "POST", body = raw} = {}) {
  const request = new Request("https://example.invalid" + path, {
    method, headers: {"content-type": "application/json; charset=utf-8",
      "x-github-event": "issues", "x-hub-signature-256": sign(raw), ...headers},
    ...(method === "GET" ? {} : {body, duplex: "half"})
  });
  const messages = [];
  const response = await worker.fetch(request, {
    GITHUB_WEBHOOK_SECRET: secret, GITHUB_REPOSITORY: repo,
    ISSUES: {async send(...args) { messages.push(args); }}, ...env
  });
  assert.equal(await response.text(), "");
  return {status: response.status, messages};
}

async function reject(options, status) {
  assert.deepEqual(await post(options), {status, messages: []});
}

test("send exactly the signed text, including whitespace and JSON escapes", async () => {
  assert.deepEqual(await post(), {status: 202, messages: [[
    {version: 1, event: "issues", signature: sign(source), raw: source}, {contentType: "json"}
  ]]});
});

test("fail closed on wrong routes, method, content type, event and missing bindings", async () => {
  await reject({method: "GET"}, 405);
  for (const path of ["/", route + "/", route + "?a=b", "/hooks/github/issues"])
    await reject({path}, 404);
  await reject({headers: {"content-type": "text/plain"}}, 415);
  await reject({headers: {"content-encoding": "gzip"}}, 415);
  await reject({headers: {"x-github-event": "issue_comment"}}, 403);
  for (const env of [{ISSUES: undefined}, {GITHUB_REPOSITORY: ""}, {GITHUB_REPOSITORY: "*/repo"},
                     {GITHUB_WEBHOOK_SECRET: undefined}, {GITHUB_WEBHOOK_SECRET: "a".repeat(31)}])
    await reject({env}, 503);
});

test("reject bad signatures and changed bytes, including equivalent JSON", async () => {
  for (const value of ["", "sha1=abc", "sha256=" + "0".repeat(64), sign(JSON.stringify(opened))])
    await reject({headers: {"x-hub-signature-256": value}}, 403);
  await reject({body: source + " "}, 403);
});

test("valid signatures cannot admit malformed UTF-8, BOM or invalid JSON", async () => {
  // A replacement decoder would turn the corrupt byte into a valid JSON title.
  const [left, right] = source.split("🌻");
  for (const raw of [Buffer.concat([Buffer.from([0xef, 0xbb, 0xbf]), Buffer.from(source)]),
                     Buffer.concat([Buffer.from(left), Buffer.from([0xff]), Buffer.from(right)]), "{", ""])
    await reject({raw}, 400);
});

test("restrict repository, event shape, time range and title by Unicode code points", async () => {
  for (const patch of [{action: "edited"}, {action: "closed"}, {action: "reopened"},
      {repository: {full_name: repo.toLowerCase()}}, {pull_request: {}}, {comment: {}},
      {review: {}}, {check_run: {}}, {issue: null}])
    await reject({raw: JSON.stringify({...opened, ...patch})}, 403);
  const rawIssue = changes => JSON.stringify({...opened, issue: {...opened.issue, ...changes}});
  for (const patch of [{pull_request: {}}, {state: "closed"}, {id: true}, {id: 1.5}, {number: -1},
      {id: 2**53}, {title: "  "}, {title: "🌻".repeat(257)}, {body: {}}, {body: "\0"},
      {created_at: "2026-02-31T03:00:00Z"}, {created_at: new Date().toISOString().slice(0, -1)},
      {created_at: new Date(Date.now() + 360000).toISOString()},
      {created_at: new Date(Date.now() - 604801000).toISOString()}])
    await reject({raw: rawIssue(patch)}, 403);
  assert.equal((await post({raw: rawIssue({title: "🌻".repeat(256), body: null})})).status, 202);
});

test("limit actual bytes even without Content-Length, including streamed input", async () => {
  const raw = source + " ".repeat(65536 - Buffer.byteLength(source));
  const bytes = Buffer.from(raw);
  const stream = extra => new ReadableStream({
    start(controller) {
      controller.enqueue(bytes.subarray(0, 5));
      controller.enqueue(bytes.subarray(5));
      if (extra) controller.enqueue(Uint8Array.of(32));
      controller.close();
    }
  });
  assert.equal((await post({raw, body: stream(false)})).status, 202);
  await reject({raw: raw + " ", body: stream(true)}, 413);
  await reject({headers: {"content-length": "65537"}}, 413);
  await reject({headers: {"content-length": "1"}}, 400);
});

test("never report acceptance before the send promise settles", async () => {
  let started, fail;
  const sending = new Promise(resolve => {started = resolve;});
  const blocked = new Promise((_, reject) => {fail = reject;});
  const env = {ISSUES: {send() {started(); return blocked;}}};
  let complete = false;
  const attempt = post({env}).then(result => {complete = true; return result;});
  await sending;
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(complete, false);
  fail(Error("test queue unavailable"));
  assert.deepEqual(await attempt, {status: 503, messages: []});
  // Retries must keep identical bytes. Deduplication is the consumer's job.
  const retry = await post();
  assert.equal(retry.status, 202);
  assert.equal(retry.messages[0][0].raw, source);
});
