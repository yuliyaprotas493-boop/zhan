"""Read-only engineering delivery check. Caller owns the command lock and trial verification."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import re
import sqlite3
from types import SimpleNamespace

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from stage_e.decision_costs import ReadOverlap, stable_read

from batch2_protocol import Refusal
from stage_e import admission_refusal, work_order
from stage_e.project_jobs import proposal
from stage_e.project_sources import MAX_TEXT, safe_path
from .review_live import _Live, _entry, _stamp
from .review_packet import CLAUSES, check_tree, pretty, stage_digest, verify
from .review_sources import (HEX, LEAD, WORKERS, Mismatch, Sources, checksum, digest, directory,
                             encode, parse, read, require)

_MEANING = ("I independently checked the trial, its evidence and the exact written change against this goal. "
            "This is not user acceptance.")


class _Delivery(_Live):
    """Use the live read transactions and evidence stamps without inventory order admission."""
    def __init__(self, work, goal, trial, stack):
        self.stack, self.connections, self.versions = stack, {}, {}
        self.w = directory(work, private=True)
        self.stage = directory(self.w / "goals" / goal)
        self.project = directory(self.w.parent / "samples")
        home = directory(self.w.parent / "organization", private=True)
        org = parse(self.get(home / "organization.json", 128))
        require(re.fullmatch("org_[a-f0-9]{32}", org) and parse(self.get(home / "roster-v1.json", 128)) == org)
        self.registry = home / "members" / checksum(org.encode()) / "registry.sqlite3"
        self.scope = dict(org_id=org, project_id="p-" + digest([str(self.project), str(self.w)])[:24],
                          project_root_digest=digest(str(self.project)))
        require(self.scope == trial["scope"], "交付工作区不符")
        self.unit_scope = dict(org_id=org, project_id=self.scope["project_id"], goal_id=goal, revision=1)
        directory(self.w / "private", private=True)
        self.db(self.registry)
        self.db(self.w / "private/context-index.sqlite")
        self.db(self.w / "private/budget-ledger.sqlite3")

    def get(self, path, limit=8 << 20):
        self.watch(path)
        return read(path, limit)

    def tree(self, root, paths):
        # Stamps on files alone cannot detect an extra sibling arriving after the scan.
        for path in paths:
            self.watch(root, *(root / branch for branch in Path(path).parents))
        check_tree(root, paths)

    def match(self, kind, obj):
        ref = digest([kind, obj])
        require(self.get(self.w / "records" / ref, 24 << 20) == encode([kind, obj]), "缺少原始记录")
        return ref

    def people(self, goal, rows, ref):
        people = Sources.participants(self, goal, rows, ref)
        params = (self.scope["project_id"], goal)
        with self.db(self.registry) as db:
            for table in ("leases", "lease_versions", "assignments"):
                count, = db.execute("SELECT count(*) FROM " + table + " WHERE project_id=? AND goal_ref=?",
                                    params).fetchone()
                require(count == len(rows), "存在未绑定的成员任命")
            returned = db.execute("""SELECT l.runtime_id FROM leases l JOIN lease_history h
                USING(project_id,goal_ref,unit_ref,fence,member_id,assignment_id,model_id,runtime_id)
                WHERE project_id=? AND goal_ref=? AND l.state='returned' AND l.token_hash IS NULL""", params)
            require(sorted(returned) == sorted((p["runtime_id"],) for p in people), "成员控制权未归还")
            outcomes = db.execute("""SELECT runtime_id,outcome,late FROM responsibility_facts
                WHERE project_id=? AND goal_ref=? AND event_type='receipt'""", params)
            require(sorted(outcomes) == sorted((p["runtime_id"], "succeeded", 0) for p in people),
                    "成员履历与回执不符")
        return people


def _plan(s, trial, decision, tested):
    base = s.record("plan", trial["baseline"])
    policy = base["development"]
    work_order.validate_config(policy)
    require(base["objective"] == work_order.OBJECTIVE and policy["reviewer"] == digest(trial["reviewer"])
            and policy["engineer"] == trial["submission"]["engineer"]
            and all(base[k] == v for k, v in s.scope.items()))
    s.workers = base["worker_ids"]
    require(len(set(s.workers)) == len(s.workers) == base["lanes"] > 0 and set(s.workers) <= set(WORKERS))
    names = sorted(tested)
    require(1 <= len(names) <= 4 and all(type(v) is bytes and len(v) <= MAX_TEXT for v in tested.values())
            and trial["outputs"] == {"candidate/" + k: checksum(v) for k, v in tested.items()},
            "实测文件与试用版本不符")
    jobs, values, inputs = {}, {}, {}
    items = {i["path"]: i for i in base["inventory"]}
    require({k: v["sha256"] for k, v in items.items()} == trial["sources"])
    ref = parse(s.get(s.stage / "approved-plan.json", 128))
    require(HEX.fullmatch(ref))
    kind, plan = parse(s.get(s.w / "records" / ref, 24 << 20))
    require(kind == "plan" and s.match(kind, plan) == ref and len(plan["jobs"]) == len(names))
    for i, name in enumerate(names, 1):
        uid, item = f"file-{i}", items[safe_path(name)]
        before = s.get(s.project / name, MAX_TEXT)
        source = dict(path=name, sha256=checksum(before))
        require(source["sha256"] == item["sha256"] and
                s.match("source", dict(text=json.dumps(source, sort_keys=True))) == item["ref"])
        job = plan["jobs"][i-1]
        old, new = job["old"].encode(), job["new"].encode()
        require(old and old != new and 0 <= before.find(old) == before.rfind(old)
                and before.replace(old, new, 1) == tested[name], "写入计划不能还原实测文件")
        jobs[uid] = dict(op="replace", sources=[item["ref"]], output="candidate/" + name,
                         old=job["old"], new=job["new"], expected_sha256=checksum(tested[name]))
        values[uid] = tested[name]
        inputs[uid] = [dict(ref=item["ref"], sha256=checksum(before), size=len(before))]
    expected = dict(**s.scope, objective=trial["original"].strip(), policy_version=1, lanes=base["lanes"],
                    index_ref=base["index_ref"], source=trial["baseline"], jobs=list(jobs.values()),
                    owner_goal=trial["goal"], proposal=parse(s.get(s.stage / f'proposal-{trial["round"]}.json', 128)),
                    acceptance=trial["acceptance"])
    require(digest(expected) == trial["plan"] and
            encode(plan) == encode(dict(expected, trial=digest(trial), decision=digest(decision))), "计划未绑定试用")
    if len(names) > 1:
        require(s.match("source", dict(text='{"index": true}')) == base["index_ref"])
        values["index"] = pretty(trial["outputs"])
        jobs["index"] = dict(op="index", output="manifest.json", sources=[base["index_ref"]],
                             expected_sha256=checksum(values["index"]))
        inputs["index"] = [entry for group in inputs.values() for entry in group]
    return ref, plan, jobs, values, inputs, policy


def _refused_sibling(s, people, goal, uid, entry):
    """Only a documented pre-start rejection can explain a settled zero-step sibling."""
    gid, iid, scope_hash, request, provider, payload, _, actual = entry
    require(gid != goal and actual == 0 and re.fullmatch("file-[1-4]|index", uid))
    key = dict(s.unit_scope, goal_id=gid, unit_id=uid, invocation_id=iid, attempt_id=f"{gid}.{uid}.a1")
    require(digest(key) == scope_hash)
    params = (key["project_id"], gid, uid)
    returned = people.execute("""SELECT runtime_id FROM leases WHERE project_id=? AND goal_ref=? AND unit_ref=?
        AND fence=1 AND state='returned' AND token_hash IS NULL AND model_id='rust'""", params).fetchall()
    require(returned == [(iid,)] and not people.execute("""SELECT 1 FROM responsibility_facts
        WHERE project_id=? AND goal_ref=? AND unit_ref=? AND event_type IN ('first_action','attempt','receipt')""",
        params).fetchone(), "拒绝开工记录与执行履历冲突")
    meta = parse(s.get(s.w / "goals" / gid / "meta.json", 32 << 20))
    data = meta["delegation"]
    row, = (r for r in data["history"] if r["unit_id"] == uid)
    receiver = row["receiver"]
    require(meta["goalId"] == gid and meta["status"] == "blocked" and data["coreScope"] == s.scope
            and not data.get("settlementPending") and row["settled"] is True and row["phase"] == "failed"
            and row["invocation_id"] == iid and row["capability"] == "fn.fs.write" and "bundle" not in row
            and all(receiver[k] == v for k, v in admission_refusal.outcome(key, "fn.fs.write").items())
            and all(meta["receipts"][uid][k] == v for k, v in receiver.items())
            and not any(receiver.get(k) for k in ("artifacts", "startConfirmed", "retryable")))
    ref = receiver["refusalReceipt"]
    proof = s.record("receipt", ref)
    require(proof["provider_id"] == provider and proof["request_hash"] == request and digest(proof) == payload
            and encode(proof["usage"]) == encode(proof["raw"]["usage"]) == encode(admission_refusal.NO_STEP))
    root = s.w / "private/units" / scope_hash
    s.watch(root / "candidate", root / "runtime/receipts", root / "runtime/started")
    host = SimpleNamespace(folder=lambda _: root,
                           resolve=lambda r: proof if r == ref else s.record("admission_refusal", r))
    admission_refusal.verify(host, key, "fn.fs.write", ref)


def _settlement(s, goal, expected, policy):
    """All orders share one zero-token ledger. No unknown or unbound charge can be ignored."""
    with s.db(s.w / "private/budget-ledger.sqlite3") as db:
        rows = db.execute("""SELECT goal_id,invocation,scope_hash,l.request_hash,receipt,payload_hash,
                                   b.control_lease_id,actual FROM leases l JOIN resource_lines USING(lease_id)
            JOIN resource_scope s USING(lease_id) JOIN port_bindings b ON b.reservation_id=l.lease_id
            WHERE l.status='settled' AND dispatch_state='settled' AND pending=0 AND conflict IS NULL
            AND l.request_hash=s.request_hash AND l.request_hash=b.request_hash AND invocation=b.invocation_id
            AND revision=1 AND epoch=1 AND pool='execution' AND pool_id='execution'
            AND unit='steps' AND amount=1 AND actual IN (0,1) AND reserved=0 AND charged=0
            AND prompt=0 AND completion=0 AND cost IS NULL AND max_cost_usd IS NULL
            AND member_id IS NULL AND cost_unit IS NULL AND reconciled_by IS NULL AND phase='attempt' ORDER BY goal_id,invocation""").fetchall()
        n = len(rows)
        for table in ("leases", "resource_scope", "port_bindings", "resource_lines"):
            require(db.execute("SELECT count(*) FROM " + table).fetchone() == (n,), "存在未结或未绑定的预算记录")
        for table in ("member_leases", "float_limits", "pools", "lifecycle_events"):
            require(not db.execute("SELECT 1 FROM " + table + " LIMIT 1").fetchone(), "存在额外预算或用量记录")
        groups = {r[0] for r in rows}
        require(n <= policy["steps"] and len(groups) <= policy["orders"]
                and all(re.fullmatch("g-[0-9a-f]{10}", g) and sum(r[0] == g for r in rows) <= 5 for g in groups)
                and all(re.fullmatch("i-[0-9a-f]{32}", r[1]) and r[4] == "local-" + r[2]
                        and all(HEX.fullmatch(r[i]) for i in (2, 3, 5, 6)) for r in rows)
                and all(len({r[i] for r in rows}) == n for i in range(1, 7))
                and [r[:6] for r in rows if r[0] == goal] == sorted(expected)
                and db.execute("SELECT * FROM totals").fetchall() == [(1, 0, 0, 0, 0, n, 0)]
                and db.execute("SELECT name,value FROM limits").fetchall() == [("tokens", 0)]
                and db.execute("SELECT id,known,missing FROM legacy_cost").fetchall() == [(1, 0, 0)],
                "结算或用量与写入回执不符")
        with s.db(s.registry) as people:
            runs = people.execute("""SELECT goal_ref,runtime_id,model_id,state,unit_ref FROM lease_history
                WHERE project_id=? ORDER BY goal_ref,runtime_id""", (s.scope["project_id"],)).fetchall()
            require([run[:4] for run in runs] ==
                    [(r[0], r[1], "rust", "completed" if r[7] else "returned") for r in rows],
                    "项目施工与结算不符")
            for run, entry in zip(runs, rows):
                if entry[7] == 0:
                    _refused_sibling(s, people, goal, run[4], entry)


def _written(s, meta, row, unit, ref, plan, job, value):
    key, b, data = row["_key"], row["bundle"], meta["delegation"]
    uid, gid, iid = key["unit_id"], key["goal_id"], key["invocation_id"]
    path = f'work/{gid}/' + job["output"]
    deps = sorted([[f'work/{gid}/' + j["output"], j["expected_sha256"]]
                   for j in plan["jobs"]]) if uid == "index" else []
    ticket = {k: key[k] for k in ("goal_id", "revision", "unit_id", "attempt_id", "invocation_id")}
    ticket.update(station=data["stations"][unit["participant"]], station_generation=1, capability="fn.fs.write",
                  outputs=[path], plan_digest=data["plan"], run_digest=stage_digest(unit["run"]),
                  inputs=deps, group=data["groups"].get(uid))
    appointment = row["lease"]["appointment"]
    require(encode({k: row[k] for k in ticket}) == encode(ticket) == encode(appointment["ticket"])
            and appointment["member_id"] == row["member_id"] and appointment["appointment_id"] == row["appointment_id"]
            and appointment["group_lead"] == row.get("group_lead") == (LEAD if ticket["group"] else None)
            and appointment["expires_at"] == row["lease"]["expires_at"]
            and row["lease_id"] == row["lease"]["lease_id"] == digest([key, row["appointment_id"]])
            and not row.get("appointmentPending") and not row.get("reservationPending") and row["settled"] is True,
            "施工任命或派发不符")
    contract = dict(capability="fn.fs.write", key=key, scope=s.unit_scope, plan_ref=ref, plan_hash=digest(plan),
                    plan_digest=data["plan"], run_digest=ticket["run_digest"], strategy="project." + digest([s.scope, job]),
                    clauses=CLAUSES, checks={"content": ["sha256"]}, review_required=True, policy_version=1,
                    outputs=[path], materials=job["sources"], operation=job["op"], expected_sha256=checksum(value),
                    dependencies=deps, experience=None, can_correct=False, corrected=False, rework_of=None, max_chars=32768)
    require(s.match("contract", contract) == b["contract_ref"], "写入合同不符")
    root = s.w / "private/units" / digest(key)
    candidate = root / "candidate"
    s.tree(candidate, [path])
    require(s.get(candidate / path) == value == s.get(s.stage / "files" / path), "隔离副本或交付字节与实测不符")
    raw = s.get(root / "runtime/receipts" / (iid + ".json"))
    rr = parse(raw)
    require(rr["contract"] == "gen-runtime/1" and rr["status"] == "succeeded" and rr["tier"] == "function"
            and rr["sandbox"] == "in_process_confined" and rr["workspace"] == str(candidate)
            and rr["invocationId"] == iid and rr["capabilityId"] == "fn.fs.write"
            and encode(rr["output"]) == encode(dict(path=path, bytes=len(value)))
            and row["_evidence"] == [dict(kind="task_receipt", ref=f"stage-e://{gid}/runtime/receipts/{iid}",
                                          sha256=checksum(raw))], "Rust 原始回执与履历不符")
    artifacts = [dict(path=path, bytes=len(value), sha256=checksum(value))]
    receiver = {k: rr.get(k) for k in ("invocationId", "capabilityId", "tier", "status", "reason", "sandbox",
                                       "exitCode", "peakTreeRssKb", "durationMs", "processDurationMs")}
    receiver.update(artifacts=artifacts, artifact_digest=stage_digest(artifacts), stdout="", stderr="")
    result = dict(receiver, unitId=uid, station=ticket["station"], attempt=1, performedBy=row["member_id"],
                  actionLabel=unit["purpose"], attempt_id=key["attempt_id"], lease_id=row["lease_id"])
    require(encode(receiver) == encode(row["receiver"]) and row["artifact_digest"] == receiver["artifact_digest"]
            and encode(result) == encode(meta["receipts"][uid]), "交付回执不符")

    manifest = {path: checksum(value)}
    cand = s.record("candidate", b["candidate_ref"])
    require(cand == dict(key=key, contract_ref=b["contract_ref"], artifact_digest=digest(manifest), deleted=[],
                         matched=True, manifest_ref=s.match("manifest", manifest), receipt_ref=cand["receipt_ref"])
            and cand["matched"] is True)
    tool = dict(candidate_ref=b["candidate_ref"], clause_id="content", contract_ref=b["contract_ref"],
                kind="sha256", passed=True)
    require(b == dict(contract_ref=b["contract_ref"], candidate_ref=b["candidate_ref"],
                      manifest_ref=cand["manifest_ref"], artifact_digest=digest(manifest),
                      evidence_refs=[s.match("tool", tool)], history_ref=b["history_ref"]))
    proof = s.record("receipt", cand["receipt_ref"])
    usage = [dict(pool_id="execution", amount=1, unit="steps")]
    provider = "local-" + digest(key)
    receipt = dict(invocation_id=iid, provider_id=provider, receipt_sha256=checksum(raw), state="succeeded", usage=usage)
    require(encode(proof) == encode(dict(kind="receipt", key=key, provider_id=provider, usage=usage, raw=receipt,
                                         request_hash=proof["request_hash"])), "预算回执不符")
    return checksum(raw), _entry(s, row)[0]


def _mailbox(s, trial, ref):
    """Do not import a sibling order or let it conceal a request referring to this one."""
    folder = directory(s.w / "private/review-requests", private=True)
    s.watch(folder)
    requests, signed, trial_ref = {}, set(), digest(trial)
    files = list(folder.iterdir())
    require(0 < len(files) <= 64 * 18)
    for path in files:
        require(HEX.fullmatch(path.stem) and path.suffix in (".json", ".sig"))
        if path.suffix == ".sig":
            signed.add(path.stem)
            continue
        raw = s.get(path, 128 << 10)
        req = parse(raw)
        require(path.stem == checksum(raw) and pretty(req) == raw)
        if (req["check"]["key"]["goal_id"] == trial["goal"] or req["trial"] == trial_ref
                or req["plan_ref"] == ref):
            requests[path.stem] = raw
    require(signed <= {p.stem for p in files if p.suffix == ".json"}, "签名没有关联请求")
    return requests, {rid: s.get(folder / (rid + ".sig"), 64) for rid in signed & requests.keys()}


def _write_history(uid, rows, people, scope, hist):
    """Only the unsigned write snapshot can predate a sibling's receipt.

    C registers a lease before the first action. Its evidence is the exact
    assignment reference until the receipt lands. The writer itself has
    already filed its receipt, and all writes precede the index.
    """
    complete = dict(scope=scope, participants=people, coverage="registered_leases", legacy=False)
    if uid == "index":
        require(encode(hist) == encode(complete), "汇总施工履历不符")
        return
    writer = rows[uid]["invocation_id"]
    appointments = {r["invocation_id"]: r["appointment_id"] for u, r in rows.items() if u != "index"}
    by_id = {p["runtime_id"]: p for p in hist["participants"]}
    require(writer in by_id and by_id.keys() <= appointments.keys(), "施工履历不符")
    expected = []
    for person in people:
        iid = person["runtime_id"]
        if iid in by_id:
            if iid != writer and by_id[iid]["evidence_ref"] == appointments[iid]:
                person = dict(person, evidence_ref=appointments[iid])
            expected.append(person)
    require(encode(hist) == encode(dict(complete, participants=expected)), "施工履历不符")


def _reviews(s, trial, decision, ref, rows, people, inputs, receipts, pending, public):
    requests, signatures = _mailbox(s, trial, ref)
    trust = trial["reviewer"]
    reviewer = {k: trust[k] for k in ("member", "instance", "family")}
    trace = dict(mandate=trial["submission"]["mandate"], trial=digest(trial), decision=digest(decision),
                 submission=digest(trial["submission"]), independentEvidence=decision["record"]["evidence"], calls=[])
    indexed = "index" in rows
    refreshed = indexed and "index" not in pending
    require(not indexed or refreshed or set(pending) == {"index"}, "汇总须在全部初审后单独复核")
    initial = people[:-1] if indexed else people
    outstanding = {}
    for uid, row in rows.items():
        key, bundle = row["_key"], row["bundle"]
        _write_history(uid, rows, people, s.unit_scope, s.record("member_history", bundle["history_ref"]))
        versions = [people] if uid == "index" else [initial] + ([people] if refreshed else [])
        for n, participants in enumerate(versions, 1):
            history = s.match("member_history", dict(scope=s.unit_scope, participants=participants,
                                                      coverage="registered_leases", legacy=False))
            check = dict(method="changes.python-literal-splice.v1", key=key, bundle=dict(bundle, history_ref=history),
                         inputs=inputs[uid], receipt_sha256=receipts[uid], authorship=trace,
                         output_sha256=row["receiver"]["artifacts"][0]["sha256"])
            check_ref = s.match("change-check", check)
            raw = pretty(dict(protocol="zhan.development.approval.v1", scope=s.scope, signing_means=_MEANING,
                              public_key=trust["public_key"], reviewer=reviewer, check_ref=check_ref, check=check,
                              clauses=CLAUSES, plan_ref=ref, output=row["outputs"], original=trial["original"].strip(),
                              acceptance=trial["acceptance"], baseline=trial["baseline"], trial=trace["trial"]))
            rid = checksum(raw)
            require(requests.pop(rid, None) == raw, "独审请求缺失或与实测版本不符")
            if rid in signatures:
                verify(public, signatures[rid], raw)
            if n == len(versions) and uid in pending:
                require(not row.get("verification") and not row.get("review"), "待审记录已有核准")
                if rid not in signatures:
                    outstanding[rid] = raw
                continue
            require(rid in signatures, "前序签名缺失")
            clause_hash = checksum(json.dumps(CLAUSES["content"], sort_keys=True, ensure_ascii=False).encode())
            review = dict(reviewer=reviewer, candidate_ref=bundle["candidate_ref"], contract_ref=bundle["contract_ref"],
                          history_ref=history, covered=["content"], clause_hashes={"content": clause_hash},
                          reviewed_deleted=[], substitute=False, check_ref=check_ref,
                          signature=signatures[rid].hex(), verdict="pass")
            applied = s.match("review", review)
            if n == len(versions):
                require(row["verification"] == dict(review_ref=applied, history_ref=history)
                        and encode(row["review"]) == encode(dict(invocation_id=key["invocation_id"], approved=True,
                            reviewer_id=reviewer["member"], artifact_digest=row["artifact_digest"])), "消费签名不符")
    require(not requests, "出现了额外的独审请求")
    return outstanding, len(inputs) == 1 or refreshed


def _wave(s, trial, decision, tested, public):
    goal, reviewer = trial["goal"], trial["reviewer"]
    filename = s.stage / "meta.json"
    if not os.path.lexists(filename):
        return {}, False
    meta = parse(s.get(filename, 32 << 20))
    if meta["status"] == "running":
        return {}, False
    ref, plan, jobs, values, inputs, policy = _plan(s, trial, decision, tested)
    draft = proposal(ref, plan, goal)
    data, state, kernel = meta["delegation"], meta["kernelState"], meta["kernelPlan"]
    rows = {row["unit_id"]: row for row in data["history"]}
    pending = data["pending"]
    require(meta["goalId"] == goal and meta["text"] == plan["objective"] and meta["generation"] == 1
            and meta["status"] in ("awaiting_review", "completed") and meta["paused"] is False
            and meta["executionMode"] == "delegated" and not meta["modelCalls"] and not meta["decisions"]
            and data["coreScope"] == s.scope and not data.get("settlementPending")
            and len(rows) == len(data["history"]) and set(jobs) - {"index"} <= rows.keys() <= jobs.keys()
            and rows.keys() == meta["receipts"].keys() and encode(meta["attempts"]) == encode(dict.fromkeys(rows, 1))
            and all(r["phase"] in ("awaiting_review", "reviewed") for r in rows.values())
            and pending == {u: r["invocation_id"] for u, r in rows.items() if r["phase"] == "awaiting_review"}
            and bool(pending) == (meta["status"] == "awaiting_review") and (pending or rows.keys() == jobs.keys()),
            "施工单元或待审状态不符")
    require(encode(parse(s.get(s.stage / "kernel-plan.json", 32 << 20))) == encode(kernel)
            and encode(parse(s.get(s.stage / "kernel-state.json", 32 << 20))) == encode(state)
            and kernel["goalId"] == state["goalId"] == goal and kernel["objective"] == plan["objective"]
            and kernel["verdict"] == "admitted" and state["accepted"] is True and not state["errors"]
            and state["spentMicros"] == 0 and state["allDone"] is (rows.keys() == jobs.keys())
            and state["structureDigest"] == kernel["structureDigest"] == data["plan"] and HEX.fullmatch(data["plan"])
            and meta["proposal"] == kernel["proposal"] == state["proposal"] == draft
            and [(u["id"], u["status"], u["artifactRefs"], u["actualCostMicros"]) for u in state["units"]] ==
                [(uid, "done" if uid in rows else "pending", rows[uid]["outputs"] if uid in rows else [], 0)
                 for uid in jobs], "内核计划或执行状态不符")
    people = s.people(goal, rows, ref)
    # The commissioned trial has a signed author. Keep Rust separate, and compare
    # the review family against that author instead of guessing a model provider.
    work_order.separate(trial["submission"]["engineer"],reviewer)
    require(reviewer["member"] != LEAD and not reviewer["family"].casefold().startswith("rust")
            and all(reviewer["member"] != p["member_id"] and reviewer["instance"] != p["runtime_id"]
                    for p in people), "审查与执行重合")
    receipts, entries = {}, []
    for unit in draft["units"]:
        uid = unit["id"]
        if uid in rows:
            receipts[uid], entry = _written(s, meta, rows[uid], unit, ref, plan, jobs[uid], values[uid])
            entries.append(entry)
    s.tree(s.stage / "files", [rows[uid]["outputs"][0] for uid in rows])
    _settlement(s, goal, entries, policy)
    return _reviews(s, trial, decision, ref, rows, people, inputs, receipts, pending, public)


@stable_read
def delivery_wave(work: Path, goal: str, trial_raw: bytes, decision: dict, reviewer: dict,
                  tested: dict[str, bytes]) -> tuple[dict[str, bytes], bool]:
    """Return unsigned originals for a single wave. Never dispatch, sign or accept.

    Caller has locked the goal and verified the grant, trial, evidence and functional tests.
    The supplied decision includes both record and signature. Paths in tested omit candidate/.
    """
    try:
        trial = parse(trial_raw)
        require(trial_raw == encode(trial) and trial["goal"] == goal and trial["reviewer"] == reviewer
                and trial["protocol"] == work_order.TRIAL and decision["record"]["decision"] == "pass"
                and decision["record"]["request"] == checksum(trial_raw) and set(decision) == {"record", "signature"})
        work_order.check_trial(trial)
        public = Ed25519PublicKey.from_public_bytes(bytes.fromhex(reviewer["public_key"]))
        verify(public, bytes.fromhex(decision["signature"]), encode(decision["record"]))
        with ExitStack() as stack:
            s = _Delivery(work, goal, trial, stack)
            result = _wave(s, trial, decision, tested, public)
            require(all(_stamp(path) == version for path, version in s.versions.items()), "交付核对期间记录发生变化")
        return result
    except (Mismatch,ReadOverlap):
        raise
    except (OSError, sqlite3.Error, ValueError, TypeError, AttributeError, IndexError, KeyError,
            OverflowError, RecursionError, StopIteration, RuntimeError, Refusal):
        raise Mismatch("交付、审查或预算证据不可核实") from None
