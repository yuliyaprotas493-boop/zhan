"""Portable, signed change records for one completed engineering order.

The caller holds the goal lock and supplies an authorized changes.zip and an
independent reviewer identity. No key discovery, signature creation or extraction.
"""
from io import BytesIO
import json
from pathlib import Path
import re
from zipfile import BadZipFile, ZIP_STORED, ZipFile, ZipInfo

from batch2_protocol import Refusal
from stage_e import change_proof, work_order
from .review_packet import CLAUSES, pretty
from .review_sources import HEX, checksum, digest, directory, encode, parse, read, require

_MAX = 64 << 20
_REVIEW = 128 << 10
_LIMITS = change_proof._LIMITS
_INVALID = (AttributeError, BadZipFile, EOFError, IndexError, KeyError, OSError, OverflowError,
            RecursionError, Refusal, RuntimeError, TypeError, ValueError)


def _pack(records):
    """Match scripts/zhan_change_proof.py byte for byte, including Unix permissions."""
    output = BytesIO()
    with ZipFile(output, "w", compression=ZIP_STORED, allowZip64=False) as package:
        for name, data in sorted(records.items()):
            item = ZipInfo(name)
            item.create_system = 3
            item.external_attr = 0o100600 << 16
            package.writestr(item, data)
    require(output.tell() <= _MAX)
    return output.getvalue()


def _checked_packet(raw: bytes, reviewer: dict):
    """Verify before sharing a single byte of the candidate with either copy path."""
    try:
        # Bound the central directory before asking ZipFile to allocate an entry list.
        require(type(raw) is bytes and 22 < len(raw) <= _MAX and raw[-22:-18] == b"PK\x05\x06"
                and 6 <= int.from_bytes(raw[-12:-10], "little") <= 22
                and int.from_bytes(raw[-10:-6], "little") <= 4096)
        records = {}
        with ZipFile(BytesIO(raw)) as package:
            require(6 <= len(package.infolist()) <= 22 and not package.comment)
            for item in package.infolist():
                name = item.filename
                limit = _LIMITS.get(name)
                if limit is None:
                    require(re.fullmatch(r"review/[0-9a-f]{64}\.(json|sig)", name))
                    limit = 64 if name.endswith(".sig") else _REVIEW
                require(name == item.orig_filename and name not in records and item.compress_type == ZIP_STORED
                        and not item.flag_bits and not item.extra and not item.comment
                        and item.external_attr == 0o100600 << 16 and 0 < item.file_size == item.compress_size <= limit)
                records[name] = package.read(item)
        require(_pack(records) == raw)
        return change_proof.verify(records, reviewer), records
    except _INVALID:
        raise ValueError("离线复核包的结构、签名或交付字节不符。") from None


def read_packet(raw: bytes, reviewer: dict) -> dict:
    """Check an in-memory CLI packet. Trust must be supplied separately."""
    return _checked_packet(raw,reviewer)[0]


def _copy_from_verified(records,source,*,sealed=False):
    from stage_e.change_archive import _path
    from stage_e.work_site import materials
    trial = parse(records["trial.json"])
    require(trial["protocol"]==work_order.TRIAL)
    # Match the complete catalogue, including every unchanged original. Do not
    # extract an archive or use an uploaded path to discover anything on disk.
    originals = materials(source,trial["sources"],sealed=sealed)
    files = originals.copy()
    paths = {}
    for name in files:
        _path(name,paths)
    with ZipFile(BytesIO(records["changes.zip"])) as changes:
        for output,expected in trial["outputs"].items():
            name=output.removeprefix("candidate/")
            require(name in files and output=="candidate/"+name)
            raw=changes.read("修改后/"+name)
            require(checksum(raw)==expected)
            files[name]=raw
    from stage_e import text_scope
    if text_scope.program(trial["reviewer"],"reviewer"):
        from . import text_audit
        report=text_audit.audit(text_scope.instruction(trial["original"],trial["submission"]),originals,files)
        require(work_order.encoded(report).decode()==parse(records["evidence.json"])["rawLogs"][text_scope.LOG])
    return files


def _trial_zip(files):
    return _pack({"project/"+path:data for path,data in files.items()})


def trial_copy(raw,reviewer,source,destination):
    """Offline. Only a verified candidate can be copied to a fresh directory."""
    from stage_e.work_site import apart, write_copy
    apart(source,destination)
    summary, records = _checked_packet(raw,reviewer)
    files = _copy_from_verified(records,source)
    expected = checksum(_trial_zip(files))
    write_copy(destination,files)
    return dict(goal=summary["goal"],trial=summary["trial"],sourceCount=len(files),
                changedCount=len(summary["files"]),trialArchiveSha256=expected)


class _Order:
    """Resolve by recorded pointers only. Never enumerate the shared review or trial inbox."""
    def __init__(self, work, goal):
        require(re.fullmatch("g-[0-9a-f]{10}", goal))
        self.work = directory(work, private=True)
        self.stage = directory(self.work / "goals" / goal)
        private = directory(self.work / "private", private=True)
        self.trials = directory(private / "trial-requests", private=True)
        self.reviews = directory(private / "review-requests", private=True)
        self.goal = goal
        self.meta = parse(read(self.stage / "meta.json", 32 << 20))
        require(self.meta["goalId"] == goal and self.meta["status"] == "completed"
                and self.meta["paused"] is False and self.meta["generation"] == 1
                and self.meta["delegation"]["pending"] == {} and not self.meta["delegation"].get("settlementPending"))
        self.ref = parse(read(self.stage / "approved-plan.json", 128))
        self.plan = self.record("plan", self.ref)

    def record(self, kind, ref):
        require(HEX.fullmatch(ref))
        raw = read(self.work / "records" / ref, 24 << 20 if kind == "plan" else _REVIEW)
        label, obj = parse(raw)
        require(label == kind and raw == encode([kind, obj]) and checksum(raw) == ref)
        return obj

    def trials_for_goal(self, reviewer):
        plan = self.plan
        previous = None
        for number in (1, 2):
            ref = parse(read(self.stage / f"trial-{number}.json", 128))
            require(HEX.fullmatch(ref))
            raw = read(self.trials / (ref + ".json"), _LIMITS["trial.json"])
            decision = read(self.trials / (ref + ".decision"), _LIMITS["trial.decision"])
            evidence = read(self.trials / (ref + ".evidence"), _LIMITS["evidence.json"])
            signed = parse(decision)
            row = signed["record"]
            require(checksum(raw) == ref and encode(signed) == read(self.stage / f"decision-{number}.json", 8192)
                    and set(signed) == {"record", "signature"})
            trial = parse(raw)
            require(trial["protocol"] == work_order.TRIAL and trial["goal"] == self.goal
                    and trial["round"] == number and trial["submission"]["previous"] == previous
                    and trial["original"].strip() == self.meta["text"] and trial["baseline"] == plan["source"]
                    and trial["scope"] == self.meta["delegation"]["coreScope"])
            if row["decision"] == "pass":
                break
            require(number == 1 and row["decision"] == "revise")
            work_order.verify(reviewer, row, signed["signature"])
            change_proof.check_trial_evidence(raw, row, evidence, reviewer)
            previous = dict(request=ref, decision=digest(signed), reason=row["reason"], outputs=digest(trial["outputs"]))
        for kind in ("trial", "decision", "proposal", "order"):
            require({p.name for p in self.stage.glob(kind + "-*.json")} ==
                    {f"{kind}-{i}.json" for i in range(1, number + 1)})
        require(plan["owner_goal"] == self.goal and plan["trial"] == ref and plan["decision"] == digest(signed)
                and plan["objective"] == self.meta["text"] and plan["acceptance"] == trial["acceptance"]
                and digest({k: v for k, v in plan.items() if k not in ("trial", "decision")}) == trial["plan"])
        return trial, {"trial.json": raw, "trial.decision": decision, "evidence.json": evidence}

    def reviews_for_goal(self, trial, reviewer, records):
        rows = self.meta["delegation"]["history"]
        units = {row["unit_id"]: row for row in rows}
        expected = {f"file-{i + 1}" for i in range(len(trial["outputs"]))}
        if len(expected) > 1:
            expected.add("index")
        draft = self.meta["proposal"]["units"]
        require(len(units) == len(rows) == len(draft)
                and units.keys() == expected == self.meta["receipts"].keys() == {unit["id"] for unit in draft}
                and all(unit["run"]["input"]["plan_ref"] == self.ref for unit in draft))
        scope = dict(goal_id=self.goal, revision=1, org_id=trial["scope"]["org_id"], project_id=trial["scope"]["project_id"])
        people = [dict(member_id=r["member_id"], runtime_id=r["invocation_id"], model_family="rust",
                       evidence_ref=f'stage-e://{self.goal}/runtime/receipts/{r["invocation_id"]}')
                  for _, r in sorted(units.items())]
        final = dict(scope=scope, participants=people, coverage="registered_leases", legacy=False)
        history = digest(["member_history", final])
        self.record("member_history", history)
        if "index" in units:
            # Before the fan-in, the only missing participant was the index writer.
            initial = digest(["member_history", dict(final, participants=people[:-1])])
            self.record("member_history", initial)
        identity = {k: reviewer[k] for k in ("member", "instance", "family")}
        clause_hash = checksum(json.dumps(CLAUSES["content"], sort_keys=True, ensure_ascii=False).encode())
        for uid, row in units.items():
            verdict = dict(invocation_id=row["invocation_id"], reviewer_id=reviewer["member"], approved=True,
                           artifact_digest=row["artifact_digest"])
            require(row["phase"] == "reviewed" and row["settled"] is True and encode(row["review"]) == encode(verdict)
                    and row["verification"]["history_ref"] == history)
            applied = self.record("review", row["verification"]["review_ref"])
            check = self.record("change-check", applied["check_ref"])
            require(applied["verdict"] == "pass" and applied["reviewer"] == identity and applied["history_ref"] == history
                    and check["bundle"] == dict(row["bundle"], history_ref=history)
                    and check["key"]["unit_id"] == uid and check["key"]["invocation_id"] == row["invocation_id"]
                    and self.meta["receipts"][uid]["invocationId"] == row["invocation_id"])
            versions = [initial, history] if "index" in units and uid != "index" else [history]
            for version in versions:
                current = dict(check, bundle=dict(check["bundle"], history_ref=version))
                check_ref = digest(["change-check", current])
                self.record("change-check", check_ref)
                payload = pretty(dict(protocol="zhan.development.approval.v1", scope=trial["scope"],
                    signing_means=change_proof._MEANING, public_key=reviewer["public_key"], reviewer=identity,
                    check_ref=check_ref, check=current, clauses=CLAUSES, plan_ref=self.ref, output=row["outputs"],
                    original=self.meta["text"], acceptance=trial["acceptance"], baseline=trial["baseline"],
                    trial=self.plan["trial"]))
                rid = checksum(payload)
                name = "review/" + rid
                records[name + ".json"] = read(self.reviews / (rid + ".json"), _REVIEW)
                signature = records[name + ".sig"] = read(self.reviews / (rid + ".sig"), 64)
                require(records[name + ".json"] == payload)
                # Both original and refreshed signatures must have been consumed for these bytes.
                review = dict(reviewer=identity, covered=["content"], clause_hashes={"content": clause_hash},
                              candidate_ref=row["bundle"]["candidate_ref"], contract_ref=row["bundle"]["contract_ref"],
                              reviewed_deleted=[], substitute=False, check_ref=check_ref, history_ref=version,
                              signature=signature.hex(), verdict="pass")
                review_ref = digest(["review", review])
                if version == history:
                    require(review_ref == row["verification"]["review_ref"])
                else:
                    self.record("review", review_ref)


def build(work: Path, goal: str, changes: bytes, reviewer: dict, *, trial_copy=False) -> bytes:
    """Collect the approved trial and all review waves, never sibling or superseded records."""
    try:
        require(type(changes) is bytes and 0 < len(changes) <= _LIMITS["changes.zip"])
        order = _Order(work, goal)
        trial, records = order.trials_for_goal(reviewer)
        records["changes.zip"] = changes
        order.reviews_for_goal(trial, reviewer, records)
        result = change_proof.verify(records, reviewer)
        require(result["goal"] == goal and result["trial"] == order.plan["trial"])
        if trial_copy:
            # Only this owner route has a known work parent and a registered
            # inventory. Offline reconstruction must keep requiring originals.
            return _trial_zip(_copy_from_verified(records,work.parent/"samples",sealed=True))
        return _pack(records)
    except _INVALID:
        raise ValueError("工单尚未完成，或试用、交付和独审记录不一致。") from None
