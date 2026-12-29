"""Read-only R22 trial provenance. No service, credentials, inference, signing or dispatch."""
import difflib
import hashlib
import io
import json
from pathlib import Path
import re
import sqlite3
import stat
import subprocess
from tempfile import TemporaryDirectory

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

HERE = Path(__file__).resolve().parent
BASE = "e2aab1b61b35e998fdecc1a1045a086510700450"
LIST36_BASE="77bedf6d8985c65d87447aa4e307cfa9c60b088e"
BLIND8_BASE="87f44477a7b50bc913c79439b01b572b52e7801b"
HEX = re.compile("[a-f0-9]{64}")


def require(ok, label):
    if not ok:
        raise ValueError(label)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(x):
    return sha(encode(x))


def pretty(x):
    return (json.dumps(x, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def pairs(items):
    require(len(dict(items)) == len(items), "duplicate JSON key")
    return dict(items)


def parse(data):
    return json.loads(data, object_pairs_hook=pairs)


def raw(path):
    st = path.lstat()
    require(path.absolute() == path.resolve(strict=True) and stat.S_ISREG(st.st_mode)
            and st.st_nlink == 1, "indirect file")
    body = path.read_bytes()
    require(path.lstat().st_ctime_ns == st.st_ctime_ns and len(body) == st.st_size, "file changed while reading")
    return body


def read(path):
    return parse(raw(path))


def snapshot(path):
    """Use a private copy including the WAL. Never open the original SQLite DB for writing."""
    wal = Path(str(path) + "-wal")

    def collect():
        return raw(path), raw(wal) if wal.exists() else b""

    base, frames = collect()
    require((base, frames) == collect(), "unstable ledger")
    with TemporaryDirectory(dir=HERE) as tmp:
        local = Path(tmp) / "snapshot"
        local.write_bytes(base)
        if frames:
            Path(str(local) + "-wal").write_bytes(frames)
        db = sqlite3.connect(local.as_uri() + "?mode=ro", uri=True)
        try:
            require(db.execute("pragma quick_check").fetchall() == [("ok",)], "invalid ledger")
            clone = sqlite3.connect(":memory:")
            db.backup(clone)
        finally:
            db.close()
    clone.row_factory = sqlite3.Row
    return clone


def one(db, query, *args):
    row, = db.execute(query, args).fetchall()
    return dict(row)


def rebuild(files, sources, edits):
    """Resolve each old span in immutable source bytes. Also reconstruct the exact trial diff."""
    require(1 <= len(edits) <= 8, "edit count")
    changes = {}
    for e in edits:
        require(set(e) == {"path", "old", "new"}, "unexpected edit")
        name = e["path"]
        before = files[name]
        old, new = e["old"].encode(), e["new"].encode()
        pos = before.find(old)
        require(old and old != new and 0 <= pos == before.rfind(old), "non-unique replacement")
        changes.setdefault(name, []).append((pos, pos + len(old), new))
    jobs, output, patch = [], {}, []
    for name, spans in sorted(changes.items()):
        before = after = files[name]
        right = len(before)
        last = max(end for _, end, _ in spans)
        for start, end, replacement in sorted(spans, reverse=True):
            require(end <= right, "overlap")
            after = after[:start] + replacement + after[end:]
            right = start
        require(before != after and 0 < len(after) <= 4 * 1024 * 1024, "unchanged or invalid file")
        out = "candidate/" + name
        output[out] = after
        jobs.append(dict(op="replace", output=out, sources=[sources[name]["ref"]],
                         old=before[right:last].decode(), new=after[right:len(after)-len(before)+last].decode(),
                         expected_sha256=sha(after)))
        left, right = ['"' + p + '/' + name + '"' for p in "ab"]
        patch.append(f"diff --git {left} {right}\n")
        for line in difflib.unified_diff(io.StringIO(before.decode()).readlines(),
                                         io.StringIO(after.decode()).readlines(), left, right):
            patch.append(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n")
    return jobs, output, "".join(patch)


def check_quoted_button(wish, files, result):
    # Independent inspection of the fixed R22 snapshot, without using the producer's locator.
    name = "src/stage-e-genui/v9/DiscussionSheet.tsx"
    require(sha(wish.encode()) == "de9f84d58aa750ba1ddbc419162219aaa47ac730923cb73836fbe099135b5f62"
            and name in files and sha(files[name].encode()) ==
            "056e3f075961dab2d0c22adb94a4e2d9c86bc72496df06e0537e66ac4d058644", "button baseline")
    caption, = re.findall("“([^”]+)”", wish)
    lines = files[name].splitlines()
    require(caption == "加入比较" and sum(s.count(caption) for s in files.values()) == 1
            and 'const label = {option: "加入比较",' in lines[94] and "}[kind];" in lines[95]
            and '(kind === "option" && note.options.includes(text.trim()))' in lines[112]
            and '<button className="btn-primary" type="submit" disabled={busy || blocked}' in lines[147]
            and '{busy ? "保存中…" : label}' in lines[147], "quoted caption and original predicate")
    require(result.get("preflight") == "clean" and result["selection"] ==
            dict(subject=caption, button=dict(path=name, line=148), understanding=result["understanding"]),
            "unbound button")
    print("Static source matched option label 95, original constraint 113, submit 148", caption)


def check_editor(wish, files, result):
    name = "src/stage-e-genui/v9/DiscussionSheet.tsx"
    require(sha(wish.encode())=="4ac1f86ba1455b68dd8ca43d390dc2efa9899dc1251439fd7436b01804daed1f"
            and name in files and sha(files[name].encode())==
            "056e3f075961dab2d0c22adb94a4e2d9c86bc72496df06e0537e66ac4d058644", "not the authorized edit action")
    lines = files[name].splitlines()
    label, = re.findall("“([^”]+)”",wish)
    require(label=="修改想法" and 'button("修改想法", () => setEditing({kind: "revise"}))' in lines[259]
            and '<Editor key={editingKind} note={note} edit={editing}' in lines[343]
            and 'function Editor(' in lines[85] and 'const {kind} = edit;' in lines[88]
            and 'useState(kind === "revise" ? note.text' in lines[90]
            and 'kind !== "withdraw" && kind !== "remember" && <textarea ' in lines[142]
            and 'value={text}' in lines[143] and 'onChange={e => setText(' in lines[144], "broken transition")
    require(result["selection"]==dict(subject=label,understanding=result["understanding"],
            editor=dict(path=name,line=143,component="Editor",tag="textarea")) and result["preflight"]=="clean",
            "wrong field or editor")
    print("Static source matched opener 260, component 344/86, initial value 91, textarea 143-145")


LIST_WISH = "dc795f09242bf7715b09626c575c5485d1cfa797277c49d82c1cf1abafd41b7a"


def check_collection(wish,files,result):
    path="src/stage-e-genui/v9/Wishes.tsx"
    parent="src/stage-e-genui/v9/SpaceViews.tsx"
    modern=len(files)==36
    source,view_hash,call,call_recent,component,group,title=(
        ("066edc3da1bdf49e6c14027f6fd2a1390f7299a33eebe95e6911771c80e96470",
         "4fb7cb1acbbae1d9fae9ffd64f7890c42090fef88f18189e1709c85e0fc041f2",37,107,126,142,153)
        if modern else
        ("2acb81543587536a2a7bddbb96456b3f9a39f308917adff293e101ad9bf432cc",
         "3f07b3793c7ab5dd51c90f896c18ca3dbcd8cf63f0927f9ab1763b47ed2954af",34,103,107,123,133))
    require(sha(wish.encode())==LIST_WISH and sha(files[path].encode())==source
            and sha(files[parent].encode())==view_hash,"unbound list scope")
    view=files[parent].splitlines()
    rows=files[path].splitlines()
    require('m.space === "decisions"' in view[20 if modern else 19] and '<WishList m={m} />' in view[call-1]
            and '<WishList m={m} recent />' in view[call_recent-1]
            and 'function WishList(' in rows[component-1] and 'if (!m.discussions) return null;' in rows[component+1]
            and 'open.slice(0, 3)' in rows[component+5] and 'groups.map' in rows[group-1]
            and 'rows.map(t =>' in rows[group+1] and 'card-compact-title">{t.text}' in rows[title-1]
            and '{hint(t)}' in rows[title],"unexpected list or hidden hint")
    value=result["selection"]
    subject=value["subject"]
    require(type(subject) is str and subject in wish and any(x.isalnum() for x in subject)
            and value==dict(subject=subject,understanding=result["understanding"],
                            collection=dict(component="WishList",line=group,path=path,field="text"))
            and result["preflight"]=="clean","unbound rendered field")
    print(f"Static source matched full list vs recent at {call}/{call_recent}, WishList {component}, groups {group}, visible text {title}")


DISCARD_WISH = "561cc50c10e13c48a253d14bbdac435017ae7dcef72ab9b426c891bd1eb60dca"
KEY_WISH = "a97ff2eb325cbca6c1b21d0c8f5ed214ad847fd4ca9e5fbae96aaeec7c926d41"


def check_key_action(wish,files,result):
    view="src/stage-e-genui/v9/ShellChrome.tsx"
    state="src/stage-e-genui/v9/useMuseV9State.ts"
    require(sha(wish.encode())==KEY_WISH and sha(files[view].encode())==
            "89e3bcca0fbaafbf1575d36510ffc3fa49f5e9f7b81f3fc70ebf9b2ae01e0cc6"
            and sha(files[state].encode())=="316bbbb0e41b99bb3bf23f73cbedbb6ea8c7f96a84be0bffd03fb0d13f236820",
            "unrecognized key action source")
    chrome=files[view].splitlines()
    actions=files[state].splitlines()
    label,=re.findall("“([^”]+)”",wish)
    require('function ShellChrome(' in chrome[8] and "<button" in chrome[59]
            and f'aria-label="{label}"' in chrome[62] and 'm.setMode("drawer")' in chrome[63]
            and 'e.key !== "Escape"' in actions[157]
            and all(name in actions[line-1] for line,name in ((159,"cardCtx"),(163,"msgCtx"),(167,"replyTarget")))
            and 'mode !== "idle"' in actions[170] and 'setMode("idle")' in actions[171]
            and 'setSheetTarget(null)' in actions[172] and 'addEventListener("keydown", onKey)' in actions[175],
            "missing source open/close transition")
    value=result["selection"]
    require(value==dict(understanding=result["understanding"],operation=value["operation"],subject=label,
                        action=dict(path=view,line=60,component="ShellChrome"))
            and result["preflight"]=="clean","wrong key action binding")
    print("Source: ShellChrome 60, label 63, drawer 64, Escape 158, prior dismissals 159/163/167, idle 172")


def replay_result(propose, wish, files, replay, version, n, feedback, prior, *, compare=None):
    """Only the independently replayed result of a signed return may carry a selection."""
    require(type(n) is int and n in (1, 2) and type(version) is int and version >= 1, "round or protocol")
    kwargs = {}
    if n == 1:
        require(prior is None and feedback == "", "first round without feedback required")
    else:
        require(prior is not None, "unverified first trial")
        first, decision = parse(prior)
        require(decision["decision"] == "revise" and feedback == decision["reason"]
                and type(feedback) is str and feedback.strip(), "unverified revision feedback")
        if version >= 12 and "selection" in first:
            kwargs["previous"] = first
    if compare is not None:
        require(version == 18 and n == 1 and not kwargs, "comparison outside approved attempt")
        kwargs["compare"] = compare
    result = propose(wish, files, replay, feedback=feedback, version=version, **kwargs)
    fixed_button = version == 19 and sha(wish.encode()) == "de9f84d58aa750ba1ddbc419162219aaa47ac730923cb73836fbe099135b5f62"
    fixed_editor = version in (20, 21) and sha(wish.encode())=="4ac1f86ba1455b68dd8ca43d390dc2efa9899dc1251439fd7436b01804daed1f"
    fixed_list = version == 22 and sha(wish.encode())==LIST_WISH
    fixed_key = version in (24,25,26,27) and sha(wish.encode())==KEY_WISH
    if version==28:
        sheet="src/stage-e-genui/v9/DiscussionSheet.tsx"
        require(sha(wish.encode())==DISCARD_WISH and sha(files[sheet].encode())==
                "44f5260f1358ee10321d1b50492ad528e3f5f3c602312a2a175c6614bbb0a7f8"
                and result["selection"]==dict(understanding=result["understanding"],subject="补材料",
                    operation="有未保存的修改时，先让使用者决定是否放弃",
                    discard=dict(action="取消",component="Editor",line=166,path=sheet))
                and result["preflight"]=="clean" and {e["path"] for e in result["edits"]}=={sheet},
                "wrong discard binding")
    if fixed_key:
        check_key_action(wish, files, result)
        if version==27:
            require(result["selection"]["operation"]=="键盘关闭后把焦点还给打开它的按钮"
                    and sum(v.count('aria-label="菜单与对话"') for v in files.values())==1
                    and sum(v.count('m.mode === "drawer"') for v in files.values())==1,
                    "unverified opener, operation or region")
    if fixed_list:
        check_collection(wish, files, result)
    if fixed_editor:
        check_editor(wish, files, result)
    elif version == 21:
        raise ValueError("outside the v21 audit scope")
    elif version==20:
        require(sha(wish.encode())=="dc795f09242bf7715b09626c575c5485d1cfa797277c49d82c1cf1abafd41b7a"
                and "editor" not in result.get("selection",{}), "v20 scope")
    if fixed_button:
        check_quoted_button(wish, files, result)
    if version == 19 and not fixed_button:
        require(sha(wish.encode()) == "4ac1f86ba1455b68dd8ca43d390dc2efa9899dc1251439fd7436b01804daed1f"
                and "button" not in result.get("selection",{}), "not approved generic v19 replay")
    if "previous" in kwargs:
        checked = parse(prior)[0]
        require(result["edits"] != checked["edits"], "unchanged edit")
        selected = result["selection"]
        if fixed_button:
            check_quoted_button(wish, files, checked)
        elif fixed_key:
            check_key_action(wish, files, checked)
        elif fixed_list:
            check_collection(wish, files, checked)
        elif fixed_editor:
            check_editor(wish, files, checked)
        elif version in (16, 17, 18, 19, 20):
            # This protocol requires a new routing receipt on rework. Its subject
            # must still come from the owner's wish, never solely from feedback.
            require(set(selected) == {"entry","subject","understanding"}
                    and type(selected["entry"]) is int and selected["entry"] > 0
                    and type(selected["subject"]) is str and selected["subject"] in wish
                    and any(c.isalnum() for c in selected["subject"])
                    and selected["understanding"] == result["understanding"], "unbound rerouting")
        else:
            require(encode(selected) == encode(checked["selection"])
                    and result["understanding"] == checked["understanding"], "changed intent")
    return result


def check_units(n, count, calls, paths):
    expected = [f"proposal-{n}-{i}" for i in range(1, count + 1)]
    require(1 <= count <= 4 and [c["unit"] for c in calls] == expected
            and {p.name for p in paths} == set(expected), "wrong proposal calls for this round")


class Review:
    def rec(self, kind, ref):
        require(HEX.fullmatch(ref), "record reference")
        data = raw(self.work / "records" / ref)
        tag, value = parse(data)
        require(kind == tag and sha(data) == ref == digest([tag, value]), "record mismatch " + kind)
        return value

    def __init__(self, path, reviewer):
        # A stopped proposal has no trial. Its existing mandate is the only
        # read-only entry point, never a substitute for a trial or approval.
        stopped = path.name == "mandate.json" and path.parent.parent.name == "goals"
        self.pr = path.parents[2] / "private" if stopped else path.parents[1]
        self.work = self.pr.parent
        self.root = self.work.parent
        self.trust = read(reviewer)
        self.verifier = Ed25519PublicKey.from_public_bytes(bytes.fromhex(self.trust["public_key"]))
        self.source = read(self.work / "order.json")
        self.base = self.rec("plan", self.source)
        self.scope = {k:self.base[k] for k in ("org_id", "project_id", "project_root_digest")}
        self.policy = self.base["development"]
        require(self.policy["reviewer"] == digest(self.trust), "reviewer not pinned")
        # The installed kit and the developer harness use different directory pairs.
        layouts = [("src", "org"), ("samples", "organization")]
        source_name, org_name = next(((src, org) for src, org in layouts
                                     if digest(str(self.root/src)) == self.scope["project_root_digest"]),
                                    (None, None))
        require(source_name is not None, "project scope")
        self.project = self.root / source_name
        self.files, self.items = {}, {}
        for row in self.base["inventory"]:
            name = row["path"]
            require(re.fullmatch(r"src/stage-e-genui/v9/(?:styles/)?[\w.-]+\.(?:ts|tsx|css|md)", name)
                    and name not in self.items, "outside approved V9 scope")
            data = raw(self.project / name)
            item = dict(path=name, sha256=sha(data))
            require(row == dict(**item, ref=row["ref"]) and self.rec("source", row["ref"]) ==
                    {"text":json.dumps(item, sort_keys=True)}, "original source")
            self.files[name], self.items[name] = data, row
        self.revision = BASE
        if self.trust in (read(HERE/"reviewer-blind8.json"), read(HERE/"reviewer-discard28.json"), read(HERE/"reviewer-blind9.json"), read(HERE/"reviewer-blind10.json"), read(HERE/"reviewer-resealed11.json"),
                           *(read(HERE/("reviewer-"+n+".json")) for n in ("touch31","theme31","groups31","blind12","blind13","blind14"))):
            self.revision = BLIND8_BASE
        elif self.trust == read(HERE/"reviewer-list36.json"):
            self.revision = LIST36_BASE
        if self.revision in {BLIND8_BASE,LIST36_BASE}:
            names = subprocess.check_output(["git","ls-tree","-r","--full-tree","--name-only",self.revision,
                                             "src/stage-e-genui/v9"],cwd=HERE,text=True).splitlines()
            require(len(names)==36 and sorted(names)==list(self.files)
                    and all(subprocess.check_output(["git","show",self.revision+":"+k],cwd=HERE)==v
                            for k,v in self.files.items()),"different 36-file source inventory")
        else:
            require(len(self.files) == 32 and list(self.files) == sorted(self.files), "V9 inventory")
        self.gid = path.parent.name if stopped else read(path).get("goal") or read(path)["check"]["key"]["goal_id"]
        require(re.fullmatch("g-[0-9a-f]{10}", self.gid), "goal")
        self.folder = self.work / "goals" / self.gid
        self.mandate = self.rec("mandate", read(self.folder / "mandate.json"))
        self.body = self.mandate["body"]
        require(self.mandate["goal"] == self.gid and self.body["executionMode"] == "development"
                and self.body["project"] == self.source, "mandate")
        db, = (self.root / org_name / "members").glob("*/registry.sqlite3")
        self.people = snapshot(db)
        self.money = snapshot(self.pr / "budget-ledger.sqlite3")
        self.calls = []
        self._verified_first = None

    def proposal_call(self, unit, req):
        sub = self.folder / unit
        b, s = read(sub / "bound.json"), read(sub / "settled.json")
        iid = "i-" + digest([self.gid, unit, self.source])[:32]
        key = dict(org_id=self.scope["org_id"], project_id=self.scope["project_id"], goal_id=self.gid,
                   revision=1, unit_id=unit, invocation_id=iid, attempt_id="1")
        order = self.rec("order", b["order"])
        ctx = self.rec("context", b["context"])
        addr, = order["inputs"]
        require(order["key"] == b["key"] == key and order["clause_refs"] == [digest(self.mandate)]
                and order["purpose"] == "change-proposal" and order["capability"] == "local.code.proposal"
                and ctx["source_refs"] == [addr] and self.rec("source", addr) == dict(text=ctx["text"])
                and parse(ctx["text"]) == req, "proposal prompt or order")
        rr = raw(self.pr / "units" / digest(key) / "runtime/receipts" / (iid + ".json"))
        result = parse(rr)
        receipt = self.rec("receipt", s["receipt_ref"])
        c = result["counts"]
        total = c["total"]
        provider = "offline-" + digest(result)
        usage = [dict(amount=1, pool_id="proposal", unit="steps"),
                 dict(amount=total, pool_id="proposal", unit="tokens")]
        require(all(type(c[k]) is int and c[k] >= 0 for k in ("total","prompt","completion"))
                and 0 < total == c["prompt"] + c["completion"] <= req["context"]
                and c["completion"] <= req["tokens"], "usage")
        require(result["request"] == digest(req) and result["engine"] == self.policy["engine"]
                and result["invocationId"] == iid and result["goalId"] == self.gid
                and result["status"] == s["state"] == "succeeded" and result["capabilityId"] == order["capability"]
                and receipt["key"] == key and receipt["provider_id"] == provider and receipt["usage"] == usage
                and receipt["request_hash"] == digest([order, b["context"]])
                and receipt["raw"] == dict(invocation_id=iid, provider_id=provider, usage=usage,
                                           state="succeeded", receipt_sha256=sha(rr)), "proposal receipt")
        fields = req["schema"]["properties"]
        role = "engineering" if "edits" in fields else "architecture" if "locations" in fields else "decision"
        actor = self.mandate["team"][role]["holder"]
        assignment = self.rec("assignment", order["assignment_ref"])
        aid = assignment["assignment_id"]
        row = one(self.people, "SELECT member_id,authority_ref,goal_ref,unit_ref,project_id FROM assignments "
                  "WHERE assignment_id=?", aid)
        require(row == dict(member_id=actor,authority_ref=digest(self.mandate),goal_ref=self.gid,unit_ref=unit,
                            project_id=key["project_id"]) and actor == order["member_id"] != self.trust["member"]
                and all(assignment[k] == v for k,v in key.items()) and assignment["runtime_id"] == iid, "author")
        fact = self.fact(key, actor, sha(rr))
        require(fact["assignment_id"] == aid and fact["model_id"] == assignment["model_id"], "assignment")
        bill = self.bill(iid, provider)
        require(bill["charged"] == total and bill["pool"] == "proposal"
                and bill["request_hash"] == receipt["request_hash"], "proposal charge")
        resources = self.money.execute("SELECT pool_id,unit,amount,actual FROM resource_lines WHERE lease_id=?",
                                       (bill["lease_id"],)).fetchall()
        require(sorted(tuple(r) for r in resources) ==
                [("proposal","steps",1,1),("proposal","tokens",req["context"],total)], "resource reconciliation")
        self.calls.append(dict(unit=unit,order=b["order"],context=b["context"],receipt=s["receipt_ref"],
                               fact=fact["fact_id"],sha256=sha(rr),tokens=total))
        print("Settled", unit, role, total, sha(rr))
        return result["raw"]

    def fact(self, key, actor, checksum):
        fact = one(self.people, "SELECT * FROM responsibility_facts WHERE project_id=? AND goal_ref=? "
                   "AND unit_ref=? AND event_type='receipt'", key["project_id"],self.gid,key["unit_id"])
        iid = key["invocation_id"]
        ref = f"stage-e://{self.gid}/runtime/receipts/{iid}"
        require(fact["runtime_id"] == iid and fact["outcome"] == "succeeded" and not fact["late"]
                and fact["source_ref"] == ref and fact["member_id"] == actor and fact["source_system"] == "stage-e"
                and parse(fact["evidence_json"]) == [dict(kind="task_receipt",ref=ref,sha256=checksum)], "member fact")
        return fact

    def bill(self, iid, provider):
        bill = one(self.money,"SELECT lease_id,pool,charged,request_hash,status,dispatch_state,receipt,goal_id,pending,conflict FROM leases WHERE invocation=?",iid)
        require(bill["status"] == bill["dispatch_state"] == "settled" and bill["receipt"] == provider
                and bill["goal_id"] == self.gid and not bill["pending"] and not bill["conflict"], "ledger")

        return bill

    def trial(self, n, feedback):
        # Only the previously vetted offline formatters are reused. The callback reads
        # immutable receipts; it has no engine, dispatch, completion or signing interface.
        from stage_e.local_author import propose
        from stage_e.offline_inference import decode, request
        mand = digest(self.mandate)
        require(read(self.folder / f"requested-{n}.json")["mandate"] == mand, "attempt owner")
        ref = read(self.folder / f"proposal-{n}.json")
        entry = self.rec("proposal", ref)
        count = 0
        start = len(self.calls)

        def replay(system, user, schema, limit):
            nonlocal count
            count += 1
            require(count <= 4, "too many calls")
            if count == 1 and n == 2 and self.mandate.get("authorVersion") in (16, 17, 18, 19, 20, 21, 22, 24, 25, 26, 27) and self._verified_first:
                if "selection" in parse(self._verified_first)[0]:
                    require("operation" in schema["properties"] and self.body["text"] in user,
                            "missing fresh routing for original wish")
            req = request(system, user, schema, limit, engine=self.policy["engine"])
            return decode(self.proposal_call(f"proposal-{n}-{count}", req))

        compare = None
        if n == 1 and self.mandate.get("comparisons"):
            from reuse_audit import approved_lookup
            compare = approved_lookup(self, entry["result"]["comparison"])
        result = replay_result(propose, self.body["text"], {k:v.decode() for k,v in self.files.items()},
                               replay, self.mandate.get("authorVersion",1), n, feedback, self._verified_first, compare=compare)
        check_units(n, count, self.calls[start:], self.folder.glob(f"proposal-{n}-*"))
        if compare:
            categories = [set(parse(self.rec("context", c["context"])["text"])["schema"]["properties"])
                          for c in self.calls[start:]]
            require(count == 3 and all(key in cat for key,cat in zip(("operation","locations","edits"),categories))
                    and all("entry" not in cat for cat in categories), "extra or missing comparison call")
        require(encode(entry) == encode(dict(round=n, mandate=mand, result=result)), "proposal replay")
        jobs, outputs, patch = rebuild(self.files, self.items, result["edits"])
        require(1 <= len(jobs) <= self.policy["files"] <= 4, "change scope")
        plan = dict(**self.scope, objective=self.body["text"].strip(), policy_version=1, lanes=self.base["lanes"],
                    index_ref=self.base["index_ref"],source=self.source,jobs=jobs,owner_goal=self.gid,
                    proposal=ref,acceptance=result["acceptance"])
        trial = dict(protocol="zhan.change.trial.v1",scope=self.scope,goal=self.gid,original=self.body["text"],
                     round=n,plan=digest(plan),author=self.mandate["team"]["engineering"]["holder"],
                     baseline=self.source,reviewer=self.trust,understanding=result["understanding"],
                     acceptance=result["acceptance"],rationale=result["rationale"],patch=patch,
                     outputs={k:sha(v) for k,v in outputs.items()},sources={k:sha(v) for k,v in self.files.items()})
        h = digest(trial)
        loc = self.pr/"trial-requests"
        require(read(self.folder/f"trial-{n}.json") == h and raw(loc/(h+".json")) == encode(trial), "trial bytes")
        verdict = read(loc/(h+".decision"))
        require(set(verdict) == {"record","signature"} and verdict == read(self.folder/f"decision-{n}.json"),
                "decision copy")
        row = verdict["record"]
        self.verifier.verify(bytes.fromhex(verdict["signature"]), encode(row))
        require(set(row) == {"request","decision","reason","evidence"} and row["request"] == h
                and row["decision"] in ("pass","revise") and type(row["reason"]) is str
                and 1 <= len(row["reason"]) <= 640 and row["reason"].strip(), "signed record")
        evidence = raw(HERE / ("trial-"+h[:12]+".json"))
        proof = parse(evidence)
        require(sha(evidence) == row["evidence"] and proof["requestOriginal"].encode() == encode(trial)
                and proof["requestSHA256"] == h and proof["base"] == self.revision
                and proof["reason"] == row["reason"] and proof["decision"] == row["decision"], "independent evidence")
        if row["decision"] == "pass":
            # A successful run for one mandate cannot authorize the other or a new request.
            test = {
                "我只记得上次说过的几个字，想找回那条想法继续办，别让我从头再说。": "find.py",
                "我写愿望时总是到最后才发现太长。能不能边写边告诉我还剩多少字？超过上限也告诉我超了多少。像🙂这样的表情按一个字算。": "count.py",
                "我在写愿望时，能不能实时看到还剩多少字？超过限制后告诉我多了几个字，🙂也算一个字。": "count.py",
                "我写愿望的时候，想随时看到还剩多少字。超过限制时请告诉我超了几字，像🙂这样的表情算一个字。": "count.py",
            }.get(trial["original"])
            if sha(trial["original"].encode()) == "4ac1f86ba1455b68dd8ca43d390dc2efa9899dc1251439fd7436b01804daed1f":
                require(proof["testSHA256"]==sha(raw(HERE/"blind5/check.py"))==
                        "88c0b107315b707c871a3aacdfb202358d0c7afbe7c38b9ef96296a5e653675a"
                        and proof["caretSHA256"] == sha(raw(HERE/"manual-02e8855/caret.py")), "wrong editor tests")
                test = "blind5"
            elif self.mandate["authorVersion"]==32:
                cases={"blind12":("a93396bb0d864bbee9429ee60991e6b1ae66837774f67e8e909f4e674996c9f2","restored"),
                       "blind13":("7b7b90264479dc4a0e8def0222360cd97b8c182baae916844fee94493cfe3ea6","列表中能看到对应选择 [True, True]"),
                       "blind14":("8fde4147507863f37b4020b02519f7238f4c5f0cbf1d179920874b2108c7a830","普通换行通过")}
                job=self.root.name
                script,marker=cases[job]
                require(self.revision==BLIND8_BASE and self.trust==read(HERE/("reviewer-"+job+".json"))
                        and raw(HERE/job/"wish.txt")==trial["original"].encode()
                        and proof["testSHA256"]==sha(raw(HERE/job/"check.py"))==script
                        and marker in proof["rawLogs"]["frozen.log"]
                        and "Traceback" not in proof["rawLogs"]["frozen.log"]
                        and "快捷方式未生效" not in proof["rawLogs"]["frozen.log"], "v32 test mismatch")
                test="blind32"
            elif self.mandate["authorVersion"]==31:
                names={"touch31":(9,"1122257b06609c36f5b8fe2b4532a87f56d80a3f4dd54c6312c1f5de08a8ca3a","轻点即回到全局"),
                       "theme31":(10,"86d7db91de7a2c15bcfe2280350b035ae5871fb37f31d3c85742c5923460d551","无障碍选中项 ['浅色']"),
                       "groups31":(11,"3ed2605252e69bfd3af2c2028bca24683c2b2be670265b1e20b14b1115db9fe1","三条均可打开，分组数字匹配 True True")}
                job=self.root.name
                num,script,marker=names[job]
                suite=HERE/f"blind{num}"
                require(self.revision==BLIND8_BASE and self.trust==read(HERE/("reviewer-"+job+".json"))
                        and raw(suite/"wish.txt")==trial["original"].encode()
                        and proof["testSHA256"]==sha(raw(suite/"check.py"))==script
                        and marker in proof["rawLogs"]["frozen.log"]
                        and "Traceback" not in proof["rawLogs"]["frozen.log"], "v31 frozen trial mismatch")
                test="public31"
            elif sha(trial["original"].encode())==DISCARD_WISH:
                require(self.revision==BLIND8_BASE and self.mandate["authorVersion"]==28
                        and proof["testSHA256"]==sha(raw(HERE/"blind8/check.py"))==
                        "a96f31c79c9dcd56770dfb6d0be44b4eea603ce5b4025c17aac95944dde37f94"
                        and proof["reverseSHA256"]==sha(raw(HERE/"manual-52fface/reverse.py"))==
                        "4607cb7dcf03805236e50b17129e20a4190234c75f846596be1018663bf29372",
                        "unverified discard tests")
                test="blind8"
            elif sha(trial["original"].encode())==KEY_WISH:
                require(proof["testSHA256"]==sha(raw(HERE/"blind7/check.py"))==
                        "31c19e7c41024369702b835596811258fa4a9c6d2e29f68f0b7f09a0f5ce81cc"
                        and proof["scopeSHA256"]==sha(raw(HERE/"key_scope.py")), "keyboard test mismatch")
                if self.mandate["authorVersion"]==27:
                    require(proof["originSHA256"]==sha(raw(HERE/"key_origin.py"))
                            and proof["rawLogs"]["origin.log"].splitlines()==[
                            "Origin menu menu focused 1","Origin connect menu focused 0",
                            "Origin menu menu focused 1","Other opener respected. No writes or external requests."],
                            "alternate opener not checked")
                test="blind7"
            elif sha(trial["original"].encode())==LIST_WISH:
                require(proof["testSHA256"]==sha(raw(HERE/"blind6/check.py"))==
                        "5d779bdc9862a81375352dbd4ac16e56ed0756b5bf503d17d9dc958b5e9df7b0"
                        and proof["scopeSHA256"]==sha(raw(HERE/"list_scope.py")), "list test mismatch")
                test="blind6"
            elif sha(trial["original"].encode()) == "de9f84d58aa750ba1ddbc419162219aaa47ac730923cb73836fbe099135b5f62":
                require(proof["testSHA256"] == sha(raw(HERE/"blind4"/"check.py"))
                        == "27d26b5409ce51f832b3209319e163e94cc4f14f739f799e91c2513250166fc6",
                        "unexpected fourth test")
                test = "blind4"
            elif sha(trial["original"].encode()) == "74abc3d4abd0965395ea937a5145e8f8af441e97f6cd5d9c10fc20eff5cc714a":
                require(proof["testSHA256"] == sha(raw(HERE/"blind3"/"check.py"))
                        == "33b4bd073ba4dbe364ebe6d7f4acc5a42441137c8bbe94c3364fdd3072ff4b87",
                        "unexpected blind test")
                test = "blind3"
            else:
                require(test and proof["testSHA256"] == sha(raw(HERE/test)), "wrong acceptance for wish")
            logs = proof["rawLogs"]
            require("TypeScript PASS" in logs["tsc.log"] and "built in" in logs["build.log"]
                    and proof["zipSHA256"] in logs["package.log"], "missing build proof")
            if test=="blind5":
                require(logs["frozen.log"].endswith("PASS\n") and logs["frozen.log"].count("'focused': True")==2
                        and logs["caret.log"].count("blocked []")==4 and "Traceback" not in logs["caret.log"]
                        and all(len([s for s in logs["caret.log"].splitlines() if s.startswith(w+" ")])==2
                                for w in ("320","390")), "missing focus evidence")
            if test=="blind8":
                require(logs["frozen.log"].endswith("继续、放弃、重新填写并保存通过\n")
                        and all(logs[w+".log"].splitlines()[0].endswith(" "+w)
                            and logs[w+".log"].count("draft then blank; writes=0")==2
                            and logs[w+".log"].endswith("Server confirms only the edited challenge.\n")
                            for w in ("320","390")), "missing discard or recovery evidence")
            for width in (() if test in ("blind5","blind8","public31","blind32") else ("390","1366")):
                log = logs[width + ".log"]
                if test == "blind7":
                    require("Esc 已关闭抽屉，回到任务页，焦点为 - button" in logs["frozen.log"]
                            and "直接按 Enter 后 - complementary" in logs["frozen.log"]
                            and all("Traceback" not in x for x in (log,logs["frozen.log"]))
                            and f"viewport {width} 844" in log
                            and log.count("Menu focus restored after moving inside")==2
                            and "Unrelated Escape did not target menu, no writes" in log,
                            "missing keyboard evidence")
                    continue
                if test == "blind6":
                    if self.revision == LIST36_BASE:
                        require("Revoked 6.5s [] search field False" in logs["revoked-trial.log"]
                                and "No cached title or new query after post-revocation typing" in logs["keys.log"]
                                and "Visible before reconnect after revocation []" in log,
                                "unverified revocation on list36")
                    require(all("Traceback" not in text for text in [log,logs["frozen.log"]])
                            and "列表上方可输入框数量" in logs["frozen.log"]
                            and "'游泳' [] expected []" in logs["frozen.log"]
                            and "Home unchanged" in log and "no writes, no query in URL" in log
                            and "Revoked reconnect: no discussion content" in log
                            and f"viewport {width} 844" in log, "missing list evidence")
                    continue
                if test == "blind4":
                    require("FAIL" not in log and "Traceback" not in log and "Chromium" in log
                            and f"viewport {width} 844" in log
                            and "Saved ['去楼下花园', '去河边公园']" in log
                            and re.findall(r"hint (True|False)", log) == ["False","True","True","False","False"],
                            "missing duplicate and transition evidence")
                    continue
                if test == "blind3":
                    require("FAIL" not in log and "Traceback" not in log
                            and "Chromium" in log and f" {width} 844" in log
                            and "Single action emptied input in place, no submission, next text ready" in log
                            and "Only the new thought was explicitly saved for discussion" in log,
                            "missing blind test evidence")
                    continue
                if test == "find.py":
                    privacy = logs["privacy-" + width + ".log"]
                    require(proof["privacyTestSHA256"] == sha(raw(HERE/"privacy.py"))
                            and "old match visible: False" in privacy
                            and "6.5 seconds after discussion revocation:" in privacy
                            and "Traceback" not in privacy and "FAIL" not in privacy,
                            "missing withdrawal or revocation check")
                require("FAIL" not in log and "Traceback" not in log and
                        ("Original discussion resumed:" in log if test == "find.py"
                         else "PASS 1026 code points" in log and "PASS 1024 code points" in log),
                        "missing browser proof")
        # No mailbox input or caller-supplied feedback can directly populate this snapshot.
        if n == 1:
            self._verified_first = encode([result, row])
        print("Verified signed trial", h, row["decision"], row["evidence"])
        return dict(**plan, trial=h, decision=digest(verdict)), row, outputs
