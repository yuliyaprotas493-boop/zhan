// This producer only accepts GitHub issues.opened for one repository. The
// consumer must independently verify the signed bytes, policy and current TTL.
const maxBody = 65536;
const utf8 = new TextEncoder();
const reply = status => new Response(null, {status, headers: {"Cache-Control": "no-store"}});

async function readBody(request) {
  const length = request.headers.get("content-length");
  if (length !== null && !/^\d+$/.test(length)) return reply(400);
  if (Number(length) > maxBody) return reply(413);
  if (!request.body) return reply(400);

  // A Content-Length header can be absent or wrong. Bound the stream itself.
  const reader = request.body.getReader();
  const bytes = new Uint8Array(maxBody);
  let used = 0;
  try {
    for (;;) {
      const {done, value} = await reader.read();
      if (done) break;
      if (used + value.byteLength > maxBody) {
        void reader.cancel().catch(() => {});
        return reply(413);
      }
      bytes.set(value, used);
      used += value.byteLength;
    }
  } finally {
    reader.releaseLock();
  }
  if (!used || (length !== null && Number(length) !== used)) return reply(400);
  return bytes.subarray(0, used);
}

async function verified(secret, signature, bytes) {
  const key = await crypto.subtle.importKey("raw", utf8.encode(secret),
    {name: "HMAC", hash: "SHA-256"}, false, ["verify"]);
  const mac = Uint8Array.from(signature.slice(7).match(/../g), part => parseInt(part, 16));
  return crypto.subtle.verify("HMAC", key, mac, bytes);
}

function acceptableTime(value) {
  if (typeof value !== "string" ||
      !/^\d{4}-\d{2}-\d{2}T(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d(?:\.\d+)?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)$/.test(value))
    return false;
  // Date.parse alone rolls invalid dates such as February 31 into March.
  const day = value.slice(0, 10);
  const midnight = new Date(day + "T00:00:00Z");
  if (!Number.isFinite(midnight.getTime()) || !midnight.toISOString().startsWith(day)) return false;
  const age = Date.now() - Date.parse(value);
  return age >= -300000 && age < 604800000;
}

function allowed(event, repository) {
  const issue = event?.issue;
  return event?.action === "opened" && event.repository?.full_name === repository &&
    !["pull_request", "check_run", "review", "comment"].some(key => Object.hasOwn(event, key)) &&
    issue && !Object.hasOwn(issue, "pull_request") &&
    (!Object.hasOwn(issue, "state") || issue.state === "open") &&
    Number.isSafeInteger(issue.id) && issue.id > 0 &&
    Number.isSafeInteger(issue.number) && issue.number > 0 &&
    typeof issue.title === "string" && issue.title.trim() && [...issue.title].length <= 256 &&
    !/[\0\p{Cs}]/u.test(issue.title) &&
    (issue.body == null || (typeof issue.body === "string" && !/[\0\p{Cs}]/u.test(issue.body))) &&
    acceptableTime(issue.created_at);
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname !== "/github/issues" || url.search) return reply(404);
    if (request.method !== "POST") return reply(405);
    if (!/^application\/json(?:\s*;\s*charset\s*=\s*(?:utf-8|"utf-8"))?$/i.test(
          request.headers.get("content-type") || "") || request.headers.has("content-encoding"))
      return reply(415);
    if (request.headers.get("x-github-event") !== "issues") return reply(403);
    const {GITHUB_WEBHOOK_SECRET: secret, GITHUB_REPOSITORY: repository, ISSUES} = env;
    if (typeof secret !== "string" || [...secret].length < 32 || !secret.trim() ||
        typeof repository !== "string" || !/^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(repository) ||
        repository.split("/").some(name => name === "." || name === "..") ||
        typeof ISSUES?.send !== "function") return reply(503);
    const signature = request.headers.get("x-hub-signature-256");
    if (!/^sha256=[0-9a-f]{64}$/.test(signature || "")) return reply(403);

    let bytes;
    try {
      bytes = await readBody(request);
    } catch {
      return reply(400);
    }
    if (bytes instanceof Response) return bytes;
    try {
      if (!await verified(secret, signature, bytes)) return reply(403);
    } catch {
      return reply(503);
    }

    let raw;
    try {
      // Reject BOM bytes explicitly before a decoder could strip them.
      if (bytes[0] === 0xef && bytes[1] === 0xbb && bytes[2] === 0xbf) return reply(400);
      raw = new TextDecoder("utf-8", {fatal: true}).decode(bytes);
      if (!allowed(JSON.parse(raw), repository)) return reply(403);
    } catch {
      return reply(400);
    }
    const envelope = {version: 1, event: "issues", signature, raw};
    // JSON escaping can expand a 64 KiB source beyond the queue message limit.
    if (utf8.encode(JSON.stringify(envelope)).length > 128 * 1024) return reply(413);
    try {
      await ISSUES.send(envelope, {contentType: "json"});
      return reply(202);
    } catch {
      return reply(503);
    }
  }
};
