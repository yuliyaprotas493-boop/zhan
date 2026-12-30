// One local, signed delivery. No remote registry, credentials in argv, or HTTP
// fallback. Miniflare's Queues broker is volatile. A native consumer forwards
// the envelope to the private SQLite owner and waits for the commit via pipes.
import { createRequire } from "node:module";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const lines = createInterface({input: process.stdin});
const input = lines[Symbol.asyncIterator]();
const print = value => process.stdout.write(JSON.stringify(value) + "\n");
const rejectOutbound = () => new Response(null, {status:403});
const consumer = `
export default {
  async queue(batch, env) {
    for (const message of batch.messages) {
      const {id, body, attempts} = message;
      const response = await env.OWNER.fetch("http://owner.invalid/", {
        method: "POST", body: JSON.stringify({id, body, attempts})
      });
      if (!response.ok) throw Error("not committed");
      message.ack();
      await env.OWNER.fetch("http://owner.invalid/acked", {method:"POST", body:id});
    }
  }
}`;

async function run() {
  const {Miniflare, Log, LogLevel, convertV4MiniflareOptions} = require("miniflare");
  if (require("miniflare/package.json").version !== "5.20261217.1") throw Error("runtime");
  const request = JSON.parse((await input.next()).value);
  const {repository, secret, event, signature, raw} = request;
  const acknowledged = Promise.withResolvers();
  let used = false, persisted = null;
  async function persist(req) {
    // Wait for the real consumer's ack() call after SQLite committed. A
    // Miniflare process exit alone says nothing about acknowledgement.
    if (new URL(req.url).pathname === "/acked") {
      acknowledged.resolve(persisted !== null && await req.text() === persisted);
      return new Response(null, {status:204});
    }
    if (used) return rejectOutbound();
    used = true;
    const delivery = await req.json();
    print({delivery});
    if ((await input.next()).value !== "committed") {
      acknowledged.resolve(false);
      return new Response(null, {status:503});
    }
    persisted = delivery.id;
    return new Response(null, {status:204});
  }
  const common = {modules:true, compatibilityDate:"2025-04-01", outboundService:rejectOutbound};
  const runtime = new Miniflare(convertV4MiniflareOptions({
    host:"127.0.0.1", port:0, cf:false, log:new Log(LogLevel.NONE),
    workers:[
      {...common, name:"intake", scriptPath:fileURLToPath(new URL("./worker.mjs",import.meta.url)),
        bindings:{GITHUB_WEBHOOK_SECRET:secret, GITHUB_REPOSITORY:repository},
        queueProducers:{ISSUES:"issues"}},
      {...common, name:"receiver", script:consumer,
        queueConsumers:{issues:{maxBatchSize:1, maxBatchTimeout:0, maxRetries:0}},
        serviceBindings:{OWNER:persist}},
    ]
  }));
  try {
    await runtime.ready;
    const response = await runtime.dispatchFetch("http://intake.invalid/github/issues", {
      method:"POST", body:raw, headers:{"content-type":"application/json",
        "x-github-event":event, "x-hub-signature-256":signature}
    });
    if (response.status !== 202) return print({status:response.status});
    if (await acknowledged.promise) print({status:202, committed:true, consumerAck:true});
  } finally {
    await runtime.dispose();
  }
}

try {
  await run();
} catch {
  // Never quote options, exceptions, input lines, URLs or queue payloads.
  print({status:503});
  process.exitCode = 1;
} finally {
  lines.close();
}
