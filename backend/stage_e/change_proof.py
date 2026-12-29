"""Offline binding of a trial and its signed written outputs to one portable change ZIP.

Only the caller supplies trust. Signed references do not reproduce member history,
runtime receipts or the human tests, establish current authority or imply acceptance.
"""
from hashlib import sha256
from io import BytesIO
import json
import re
from zipfile import BadZipFile, ZIP_STORED, ZipFile

from batch2_protocol import Refusal, digest
from .change_archive import archive
from .project_sources import MAX_TEXT, safe_path
from . import text_scope, work_order

_MIB = 1024 * 1024
TRIAL_V1 = "zhan.change.trial.v1"
TRIAL_V2 = "zhan.change.trial.v2"
EVIDENCE_LIMIT = 32*_MIB
_LIMITS = {"trial.json": 16*_MIB, "trial.decision": 8192, "evidence.json": EVIDENCE_LIMIT, "changes.zip": 10*_MIB}
_HEX = re.compile("[a-f0-9]{64}")
_MEANING = ("I independently checked the trial, its evidence and the exact written change against this goal. "
            "This is not user acceptance.")


def _require(ok, message="核对材料之间的记录不符。"):
    if not ok:
        raise ValueError(message)


def unique_fields(items):
    obj = dict(items)
    _require(len(items) == len(obj), "记录中有重名字段。")
    return obj


def _json(raw):
    obj = json.loads(raw.decode(), object_pairs_hook=unique_fields)
    _require(type(obj) is dict)
    return obj


def _sha(data):
    return sha256(data).hexdigest()


def _compact(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _pretty(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)+"\n").encode()


def _identity(trusted):
    _require(type(trusted) is dict and set(trusted) == {"member", "instance", "family", "public_key"}
             and all(type(x) is str and x.strip() for x in trusted.values()) and _HEX.fullmatch(trusted["public_key"]),
             "请另行提供可信的独审公钥及身份。")


def check_trial_evidence(raw, row, proof, trusted):
    """One evidence contract for the queue, a reviewer's preflight and offline verification.

    This validates content only. Each caller that consumes a verdict must also
    authenticate its signature and enforce its own rule for pass versus revision.
    """
    _identity(trusted)
    _require(0 < len(raw) <= _LIMITS["trial.json"] and 0 < len(proof) <= EVIDENCE_LIMIT)
    t, evidence = _json(raw), _json(proof)
    _require(set(row) == {"request", "decision", "reason", "evidence"} and row["decision"] in ("pass", "revise")
             and row["request"] == _sha(raw) and row["evidence"] == _sha(proof),
             "预检原件与回件摘要不符。")
    methods, logs = evidence.get("methods"), evidence.get("rawLogs")
    _require(type(methods) is list and methods and type(logs) is dict and logs, "缺少验证方法或原始日志。")
    commissioned = t["protocol"] == work_order.TRIAL
    if text_scope.reserved(trusted):
        _require(commissioned and text_scope.program(trusted,"reviewer"))
    if t["protocol"] == TRIAL_V2 or commissioned:
        _require(all(type(m) is str and m.strip() for m in methods)
                 and all(k.strip() and type(v) is str for k,v in logs.items())
                 and any(v.strip() for v in logs.values()), "验证方法和原始日志应包含可核对的文字。")
    _require(evidence["requestOriginal"].encode() == raw == _compact(t)
             and evidence["requestSHA256"] == row["request"] and evidence["decision"] == row["decision"]
             and evidence["reason"] == row["reason"] and 1 <= len(row["reason"].strip()) <= 640,
             "预检日志与签署的原文或结论不符。")
    expected = {"protocol", "reviewer", "author", "goal", "round", "scope", "plan", "baseline",
                "original", "acceptance", "patch", "sources", "outputs", "understanding", "rationale"}
    if commissioned:
        expected.add("submission")
        work_order.check_trial(t)
        if text_scope.program(trusted,"reviewer"):
            from verification import text_audit
            _require(methods==[text_scope.METHOD] and set(logs)=={text_scope.LOG}
                     and set(evidence)=={"requestOriginal","requestSHA256","decision","reason","methods","rawLogs"}
                     and row["decision"]=="pass" and row["reason"]==text_scope.VERDICT)
            report=_json(logs[text_scope.LOG].encode())
            _require(_compact(report)==logs[text_scope.LOG].encode() and _compact(evidence)==proof)
            text_audit.verify(text_scope.instruction(t["original"],t["submission"]),
                              t["sources"],t["outputs"],report)
        elif trusted["family"].casefold()==work_order.LOCAL_REVIEW:
            from verification.engineering_judgement import verify_report
            opinion=evidence.get("modelReview")
            _require(type(opinion) is dict and set(opinion)-{"prior","additional"}=={"checks","report","logs"})
            _require(opinion["logs"]=={k:_sha(v.encode()) for k,v in logs.items()})
            if "additional" in opinion:
                from verification.review_addendum import verify
                outcome=verify(raw,trusted,methods,opinion)
            else:
                outcome=verify_report(raw,opinion["checks"],opinion["report"])
            if "prior" in opinion:
                from verification.engineering_judgement import WHOLE
                from verification.review_context import match_prior
                _require(opinion["report"]["protocol"]==WHOLE)
                match_prior(raw,trusted,opinion["prior"],opinion["checks"],methods,opinion["logs"])
            _require((outcome,row["decision"]) in (("正向","pass"),("退回","revise")),
                     "本版本未取得完整、明确且与签署一致的异家族代码审阅。")
        else:
            _require("modelReview" not in evidence,"该审查身份未获本机审阅授权。")
    _require(set(t)==expected)
    _require(t["protocol"] in (TRIAL_V1, TRIAL_V2,work_order.TRIAL) and t["reviewer"] == trusted
             and type(t["author"]) is str and t["author"].strip()
             and t["author"] != trusted["member"] and re.fullmatch("g-[a-f0-9]{10}", t["goal"])
             and type(t["round"]) is int and t["round"] in (1, 2)
             and set(t["scope"]) == {"org_id", "project_id", "project_root_digest"}
             and all(_HEX.fullmatch(v) for v in (t["scope"]["project_root_digest"], t["plan"], t["baseline"]))
             and 1 <= len(t["original"].strip()) <= 1024 and type(t["patch"]) is str and t["patch"]
             and type(t["acceptance"]) is list and t["acceptance"]
             and all(type(s) is str and s.strip() for s in t["acceptance"])
             and type(t["sources"]) is dict and 1 <= len(t["sources"]) <= 99
             and type(t["outputs"]) is dict and 1 <= len(t["outputs"]) <= 4)
    for name, checksum in t["sources"].items():
        _require(safe_path(name) and _HEX.fullmatch(checksum))
    return t


def _trial(files, trusted, public):
    decision = _json(files["trial.decision"])
    row = decision["record"]
    _require(set(decision) == {"record", "signature"} and re.fullmatch("[0-9a-f]{128}", decision["signature"]))
    public.verify(bytes.fromhex(decision["signature"]), _compact(row))
    _require(row["decision"] == "pass", "未通过预检，不能作为交付证明。")
    t = check_trial_evidence(files["trial.json"], row, files["evidence.json"], trusted)
    return t, dict(trial=row["request"], decision=digest(decision), independentEvidence=row["evidence"])


def _changes(data, trial, ref, *, evidence=None):
    outputs = trial["outputs"]
    pairs, rows, inputs, units = {}, [], [], {}
    # The deterministic archive has a short central directory, no ZIP64 or comment.
    _require(data[-22:-18] == b"PK\x05\x06" and int.from_bytes(data[-10:-6], "little") < 16384)
    with ZipFile(BytesIO(data)) as package:
        entries = package.infolist()
        _require(len(entries) == 2*len(outputs)+1 and all(
            item.compress_type == ZIP_STORED and item.file_size == item.compress_size <= MAX_TEXT
            for item in entries), "修改包文件数量、大小或格式不符。")
        for i, (output, checksum) in enumerate(sorted(outputs.items()), 1):
            _require(output.startswith("candidate/"))
            path = safe_path(output[len("candidate/"):])
            before, after = package.read("修改前/"+path), package.read("修改后/"+path)
            source = dict(path=path, sha256=_sha(before))
            _require(trial["sources"][path] == source["sha256"] and _sha(after) == checksum,
                     "修改前后文件与签署版本不符。")
            pairs[path] = before, after
            rows.append(dict(path=path, before=source["sha256"], after=checksum))
            source_ref = digest(["source", dict(text=json.dumps(source, sort_keys=True))])
            inputs.append(dict(ref=source_ref, sha256=source["sha256"], size=len(before)))
            units[f"file-{i}"] = (output, checksum, [inputs[-1]])
    _require(archive(pairs, ref) == data, "修改包的路径、说明或原始字节不符。")
    if text_scope.program(trial.get("reviewer"),"reviewer"):
        # Portable proofs contain original bytes for the changed files only.
        # Recompute every changed byte and count. A complete trial additionally
        # checks omitted originals when the owner provides the full catalogue.
        from verification import text_audit
        observed=text_audit.audit(text_scope.instruction(trial["original"],trial["submission"]),
                                  {k:p[0] for k,p in pairs.items()},{k:p[1] for k,p in pairs.items()})
        report=_json(_json(evidence)["rawLogs"][text_scope.LOG].encode())
        _require(observed["matches"]==report["matches"])
    manifest = None
    if len(outputs) > 1:
        manifest = _sha(_pretty(outputs))
        units["index"] = ("manifest.json", manifest, inputs)
    return rows, units, manifest


def _check_trace(trace, refs, rounds):
    _require(set(trace) == {"trial", "decision", "independentEvidence", "mandate", "calls"}
             and all(trace[k] == v for k, v in refs.items()) and _HEX.fullmatch(trace["mandate"]),
             "交付引用了不同的试用版本或预检结论。")
    calls = trace["calls"]
    _require(type(calls) is list and rounds <= len(calls) <= 4 * rounds)
    sequence = [row["unit"] for row in calls]
    expected = []
    for attempt in range(1, rounds + 1):
        prefix = f"proposal-{attempt}-"
        count = sum(unit.startswith(prefix) for unit in sequence)
        _require(1 <= count <= 4)
        expected.extend(prefix + str(i) for i in range(1, count + 1))
    _require(sequence == expected, "提案轮次或调用顺序不符。")
    for row in calls:
        _require(all(_HEX.fullmatch(row[k]) for k in ("context", "order", "receipt", "sha256"))
                 and type(row["tokens"]) is int and row["tokens"] > 0 and type(row["fact"]) is str and row["fact"])
    for key in ("receipt", "fact", "order"):
        _require(len({row[key] for row in calls}) == len(calls))


def _review(req, trial, refs, units, trusted):
    check, goal, scope = req["check"], trial["goal"], trial["scope"]
    key, b, authorship = check["key"], check["bundle"], check["authorship"]
    uid, iid = key["unit_id"], key["invocation_id"]
    output, checksum, inputs = units[uid]
    path = f"work/{goal}/{output}"
    _require(re.fullmatch("i-[a-f0-9]{32}", iid) and _HEX.fullmatch(req["plan_ref"]))
    _require(key == dict(org_id=scope["org_id"], project_id=scope["project_id"], goal_id=goal,
                         revision=1, invocation_id=iid, unit_id=uid, attempt_id=f"{goal}.{uid}.a1")
             and type(key["revision"]) is int)
    _require(all(_HEX.fullmatch(v) for v in (b["candidate_ref"], b["contract_ref"], b["history_ref"],
                                             check["receipt_sha256"])))
    if trial["protocol"]==work_order.TRIAL:
        signed=work_order.check_trial(trial)
        _require(authorship==dict(**refs,mandate=signed["mandate"],submission=digest(signed),calls=[]),
                 "工程工单或签署来源不符。")
    else:
        _check_trace(authorship, refs, trial["round"])
    tool = dict(candidate_ref=b["candidate_ref"], contract_ref=b["contract_ref"], clause_id="content",
                kind="sha256", passed=True)
    manifest = {path: checksum}
    _require(b == dict(candidate_ref=b["candidate_ref"], contract_ref=b["contract_ref"],
                       history_ref=b["history_ref"], evidence_refs=[digest(["tool", tool])],
                       manifest_ref=digest(["manifest", manifest]), artifact_digest=digest(manifest)))
    expected = dict(method="changes.python-literal-splice.v1", key=key, bundle=b, inputs=inputs,
                    output_sha256=checksum, receipt_sha256=check["receipt_sha256"], authorship=authorship)
    identity = {k: trusted[k] for k in ("member", "instance", "family")}
    request = dict(protocol="zhan.development.approval.v1", scope=scope, signing_means=_MEANING,
                   public_key=trusted["public_key"], reviewer=identity, check_ref=digest(["change-check", expected]),
                   check=expected, clauses={"content":dict(text="核验指定文件及授权操作的输出摘要",constraints=[])},
                   plan_ref=req["plan_ref"], output=[path], original=trial["original"].strip(),
                   acceptance=trial["acceptance"], baseline=trial["baseline"], trial=refs["trial"])
    _require(_compact(req) == _compact(request), "交付签署与输入、文件或汇总不符。")
    return uid, b["history_ref"], dict(check, bundle=dict(b, history_ref=None))


def _waves(records, units):
    """Only history may differ between two signatures for a written unit."""
    seen, histories = {}, {}
    for unit, history, check in records:
        _require(seen.setdefault(unit, check) == check, "重核改动了参与历史以外的材料。")
        wave = histories.setdefault(history, set())
        _require(unit not in wave)
        wave.add(unit)
    expected = [set(units)]
    if "index" in units:
        expected.append(set(units) - {"index"})
    for wave in expected:
        _require(wave in histories.values(), "缺少文件、汇总或参与历史重核的签署。")
    _require(len(histories) == len(expected))
    _require(len({c["key"]["invocation_id"] for c in seen.values()}) == len(units))
    _require(len({c["receipt_sha256"] for c in seen.values()}) == len(units))
    for key in ("contract_ref", "candidate_ref"):
        _require(len({c["bundle"][key] for c in seen.values()}) == len(units))
    return len(histories)


def _verify(files, trusted):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    _require(type(files) is dict and 6 <= len(files) <= 22 and files.keys() >= _LIMITS.keys())
    _identity(trusted)
    files, trusted = files.copy(), trusted.copy()
    public = Ed25519PublicKey.from_public_bytes(bytes.fromhex(trusted["public_key"]))
    requests = set()
    for name, data in files.items():
        _require(type(name) is str and type(data) is bytes)
        if name in _LIMITS:
            _require(0 < len(data) <= _LIMITS[name])
        else:
            match = re.fullmatch(r"review/([0-9a-f]{64})\.(json|sig)", name)
            _require(match and (len(data) == 64 if name.endswith(".sig") else 0 < len(data) <= 128*1024))
            requests.add(match[1])
    _require(len(files) == 4 + 2*len(requests), "缺少独审请求或签名。")
    trial, refs = _trial(files, trusted, public)
    count = len(trial["outputs"])
    _require(len(requests) == (1 if count == 1 else 2*count+1), "文件、汇总或历史复核的签名数量不符。")
    rows, units, manifest = _changes(files["changes.zip"], trial, refs["trial"],evidence=files["evidence.json"])
    plans, traces, records = set(), set(), []
    for rid in sorted(requests):
        raw = files[f"review/{rid}.json"]
        _require(_sha(raw) == rid)
        public.verify(files[f"review/{rid}.sig"], raw)
        req = _json(raw)
        _require(_pretty(req) == raw)
        records.append(_review(req, trial, refs, units, trusted))
        plans.add(req["plan_ref"])
        traces.add(digest(req["check"]["authorship"]))
    _require(len(plans) == len(traces) == 1, "签署记录的计划或提案来源不一致。")
    waves = _waves(records, units)
    return dict(goal=trial["goal"], trial=refs["trial"], round=trial["round"], original=trial["original"],
                files=rows, reviewSignatures=len(records), historyWaves=waves, manifest=manifest,
                evidence=refs["independentEvidence"], package=_sha(files["changes.zip"]))


def verify(files: dict[str, bytes], trusted: dict) -> dict:
    """Verify an offline record only. No access to project files, authority or signing keys."""
    from cryptography.exceptions import InvalidSignature
    try:
        return _verify(files, trusted)
    except InvalidSignature:
        raise ValueError("独审签名与指定公钥或原件不符。") from None
    except (KeyError, TypeError, AttributeError, Refusal, BadZipFile, RecursionError, UnicodeError,
            json.JSONDecodeError, RuntimeError, OSError, OverflowError, EOFError):
        raise ValueError("核对材料不完整或格式不符。") from None
