"""Local discussion only. No project mutation, external dispatch or signature from chat."""
from contextlib import contextmanager
from json import loads
import re
import threading
from uuid import uuid4

from batch2_protocol import Refusal
from . import dialogue_store as store
from .dialogue_roles import SPECIALTIES, LEAD
from .offline_assets import MODEL_NAMES, verify
from .roster import project_members


def describe(people, question, budget):
    if question == "本机用量":
        return (f"本机回复已核实 {budget['answered']} 次，共 {budget['prompt']+budget['completion']} 个词元。"
                f"结果待核 {budget['unknown']} 次。"
                + (f"本次上限下还可用 {budget['remaining']} 次。" if budget["model"] else "当前未接模型。"))
    return "\n".join(f"{p['name']}　{p['purpose']}（{'候选，' if p['status']=='candidate' else ''}只供咨询）"
                     for p in people)


def _context(db, room, key, number, profile, *, personal=False):
    recent = store.turns(db, room, before=number+1, count=7, include_marks=False)
    item = recent.pop()
    store.check(item["id"] == key)
    withdrawn, excerpt = set(), None
    if personal:
        from .room_context import excluded, material
        withdrawn, excerpt = excluded(db, room), material(db, room, number, quote=item["quote"])
    history = []
    quote = item["quote"]
    for prior in recent:
        source_turn = prior.get("turn")
        if source_turn in withdrawn:
            continue
        # Private notes and record lookups are never fed to the model by default.
        valid = [r for r in prior["replies"] if r["state"] == "answered"]
        if valid:
            # A reply being followed up is already attached as mandatory
            # context below. Only remove that exact turn + sender, never
            # another member who happened to use the same wording.
            cited = quote["actor"] if quote and prior["id"] == quote["turn"] else None
            if cited != "me":
                history.append(dict(name="我", text=prior["text"], turn=source_turn))
            history.extend(dict(name=r["name"], text=r["text"], turn=source_turn) for r in valid if r["actor"] != cited)
    mode = item["mode"]
    assignment = SPECIALTIES.get(profile["id"], "") if mode in ("relay","brief","each","named","roundtrip") else ""
    hint = ""
    if mode in ("relay", "brief"):
        # A handoff affects future turns only. The job order was frozen at send.
        lead = mode == "brief" and profile["id"] == item["replies"][-1]["actor"]
        if lead or mode == "relay":
            replies = [r for r in item["replies"] if r["state"] == "answered"]
            if lead:
                store.check(len(replies) == len(item["replies"])-1)
                assignment = LEAD
                hint = "不同方案不能相加。以用户原话为准，核对限制，给出一份完整方案。"
                conflicts = [r["name"][:16]+note for r in replies for note in r.get("conflicts",[])]
                conflicts.extend(r["name"][:16]+r["totals"]["note"] for r in replies
                                 if r.get("totals",{}).get("attention"))
                if conflicts:
                    hint += "请先纠正与原话冲突的金额。程序提示：" + "".join(conflicts)
            else:
                hint = "你在轮流回答。可以补充或质疑前面的意见，避免重复。"
            history.extend(dict(name=r["name"], text=r["text"], required=True,
                                handoff=[room, key, key, r["actor"]]) for r in replies)
        else:
            hint = "你是本次研讨的分工成员。只从自己的职责切入，提出具体建议与风险，供负责人综合。"
    if quote:
        history.append(dict(name=quote["name"], text=quote["text"], required=True,
                            handoff=[room, key, quote["turn"], quote["actor"]]))
        if mode!="roundtrip":
            hint += "本次提问引用了前文最后一条。"
    if mode=="roundtrip":
        from .auto_handoffs import complete_context
        hint+=complete_context(room,item,profile,history)
    from .dialogue_totals import purchase
    previous = store.prior_purchase(db, room, number, mode, quote, item["text"])
    if order := purchase(item["text"],previous):
        hint = "按用户给出的数量、单价和预算逐项核对，余额算式为 "+order.calculation()+"。"+hint
    return dict(text=item["text"], history=history, context=hint, assignment=assignment,
                **({"excerpt":excerpt} if excerpt else {}))


class Dialogue:
    """One CPU worker for the owner's currently open space. The journal owns reservations."""
    def __init__(self, host, *, root=None, limit=0, ceiling=None, alternate=None):
        self.host, self.root, self.limit = host, root, limit
        bound = (limit or 10000) if ceiling is None else ceiling
        personal = getattr(host, "personal_space", False) is True
        local_project = (hasattr(host,"changes") and hasattr(host,"check_discussion_grant")
                         and getattr(host.workbench,"trial",None) and not host.rehearsal)
        store.check(type(limit) is int and 0 <= limit <= 10000 and (not limit or root)
                    and type(bound) is int and max(1,limit) <= bound <= 10000
                    and (not root or personal or (local_project and limit == 0)))
        self.fingerprint = verify(root)["fingerprint"] if root else None
        self.available = MODEL_NAMES.get(self.fingerprint)
        store.check(alternate is None or (root and personal and not limit))
        self.alternate_root = alternate
        self.alternate_fingerprint = verify(alternate)["fingerprint"] if alternate else None
        self.alternate = MODEL_NAMES.get(self.alternate_fingerprint)
        store.check(alternate is None or (self.alternate and self.available and self.alternate != self.available))
        self.allowed_alternate = None
        self.model = self.available if limit else None
        self.threads = 1
        self.ceiling = bound if self.available else 0
        self.revision = str(uuid4())
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.stopping = threading.Event()
        self.interrupted = threading.Event()
        self.started = False
        self.thread = None
        self.routines = None

    def check(self):
        try:
            return self._authorized()
        except Exception:
            self.interrupted.set()
            if orders := getattr(self,"local_orders",None):
                orders.revoke()
            if watch := getattr(self, "source_watch", None):
                watch.cancel()
            raise

    def changed(self):
        hub = getattr(self.host.workbench, "dialogue_hub", None)
        if hub is not None:
            hub.dialogue_changed()

    def _authorized(self):
        book = self.host.deliberations
        if self.stopping.is_set() or book.authorize() is not True:
            raise Refusal("DISCUSSION_GRANT_REVOKED")
        if hasattr(self.host, "changes"):
            self.host.changes.check()
        seal = getattr(self.host.workbench, "trial", None)
        if seal and not seal.intact():
            raise Refusal("INSTALL_CHANGED")
        return book

    def profiles(self):
        roster = project_members(self.host, directory=True)
        people = {p["id"]: p for p in roster["bots"]}
        # A founder is a permanent public identity. Never bind an existing
        # conversation to a seat or give a successor access to its history.
        for seat in roster["seats"]:
            mid = seat["founder"]
            people[mid] = dict(id=mid, name=seat["founderName"],
                               purpose=seat["purpose"], status=seat["status"])
        return people

    def start(self):
        with self.lock:
            if not self.started:
                with self.check()._db(write=True) as db:
                    store.setup(db)
                if self.root:
                    self.thread = threading.Thread(target=self._run, name="v9-local-conversation", daemon=True)
                    self.thread.start()
                self.started = True
            if self.interrupted.is_set():
                self._reconcile()

    def _reconcile(self):
        # At an authorization boundary settle the *whole* queue before any further
        # dispatch. A revoked owner partition must not be opened merely to mark it.
        self.interrupted.clear()
        try:
            with self.check()._db(write=True) as db:
                store.interrupt(db)
                if self.model and getattr(self.host,"personal_space",False) is True:
                    from .member_audit import record_connection
                    settled = store.usage(db, self.model, self.limit)
                    record_connection(db, 0, self.threads, settled["used"], settled["reserved"], interrupted=True)
            # A recovered workspace grant does not renew a model grant.
            # Keep the cumulative spend and launch ceiling, never an old allowance.
            self.model = self.allowed_alternate = None
            self.limit = 0
            self.revision = str(uuid4())
        except Exception:
            self.interrupted.set()
            raise

    def ensure_idle(self):
        # Called after closing HTTP admission. A fast HTTP acknowledgement
        # may still have reserved work in the asynchronous journal.
        with self.lock:
            if not self.started:
                return
            if getattr(self,"crew",None) and self.crew.busy():
                raise Refusal("WORKSPACE_REPLIES_PENDING")
            if getattr(self,"local_orders",None) and self.local_orders.busy():
                raise Refusal("WORKSPACE_REPLIES_PENDING")
            with self.check()._db() as db:
                if db.execute("SELECT 1 FROM dialogue_work WHERE status IN ('queued','running') LIMIT 1").fetchone():
                    raise Refusal("WORKSPACE_REPLIES_PENDING")

    def close(self):
        with self.lock:
            self.stopping.set()
            self.wake.set()
        if crew := getattr(self,"crew",None):
            crew.close()
        if orders := getattr(self,"local_orders",None):
            orders.close()
        if watch := getattr(self, "source_watch", None):
            watch.close()
        if hasattr(self,"_snapshot_owner"):
            from .snapshot_selection import close
            close(self)
        if self.routines:
            self.routines.close()
        if self.thread:
            self.thread.join()

    def _usage(self, db):
        view = dict(store.usage(db,self.model,self.limit), available=self.available, threads=self.threads,
                    ceiling=self.ceiling, revision=self.revision)
        if getattr(self.host, "personal_space", False) is True:
            from .member_preferences import routes
            mapping = routes(db, self.model, self.allowed_alternate)
            if mapping:
                view["routes"] = mapping
            if self.alternate:
                view.update(alternate=self.alternate, dual=bool(self.allowed_alternate))
        return view

    def _verify_models(self, names):
        for name in names:
            if name and name == self.model:
                root, expected = self.root, self.fingerprint
            else:
                store.check(name and name == self.allowed_alternate)
                root, expected = self.alternate_root, self.alternate_fingerprint
            store.check(verify(root)["fingerprint"] == expected)

    def _connect(self, body):
        store.check(self.available and set(body)-{"alternate"} in ({"model","limit","revision"},{"model","limit","revision","threads"})
                    and body["model"] == self.available and type(body["limit"]) is int)
        limit = body["limit"]
        extra = body.get("alternate")
        store.check("alternate" not in body or (limit > 0 and extra and extra == self.alternate))
        threads = body.get("threads",self.threads)
        store.check(type(threads) is int and threads in (1,2,4))
        with self.lock:
            store.check(self.revision == body["revision"],"连接设置已有变化，请重新核对。")
            if limit:
                store.check(not self.model and 1 <= limit <= self.ceiling)
                store.check(verify(self.root)["fingerprint"] == self.fingerprint)
                if extra:
                    store.check(verify(self.alternate_root)["fingerprint"] == self.alternate_fingerprint)
            with self.check()._db(write=True) as db:
                counts = self._usage(db)
                if not limit:
                    store.interrupt(db)
                else:
                    store.check(limit > counts["used"]+counts["reserved"],"累计上限需大于已用和预留的次数。")
                if getattr(self.host,"personal_space",False) is True:
                    from .member_audit import record_connection
                    record_connection(db,limit,threads,counts["used"],counts["reserved"], dual=bool(extra))
                self.check()
            self.check()
            self.model = self.available if limit else None
            self.allowed_alternate = extra
            self.threads = threads
            self.limit = limit
            self.revision = str(uuid4())
            with self.check()._db() as db:
                return dict(version=1,actionAllowed=False,usage=self._usage(db))

    def _approvals(self, body=None):
        from . import approval_inbox
        book = self.check()
        root = getattr(self.host.workbench, "approval_inbox", None)
        def verify():
            if (getattr(self.host,"personal_space",None) is not True or self.check() is not book or
                    getattr(self.host.workbench,"approval_inbox",None) != root or
                    root is not None and root != self.host.root/"approval-inbox"):
                raise Refusal("PERSONAL_SPACE_REQUIRED")
        if body is not None:
            result = approval_inbox.deny(root, body, verify)
            self.changed()
        else:
            result = approval_inbox.view(root, verify)
        verify()
        return dict(version=1, actionAllowed=False, liveDispatch=False, enabled=root is not None, **result)

    def handle(self, path, body):
        self.start()
        if path in ("feishu","issues"):
            if getattr(self.host,"personal_space",False) is not True:
                raise Refusal("PERSONAL_SPACE_REQUIRED")
            if path=="feishu":
                from .feishu_desk import handle
            else:
                from .issue_desk import handle
            return handle(self,body)
        if path == "crew":
            if getattr(self.host,"personal_space",False) is not True:
                raise Refusal("PERSONAL_SPACE_REQUIRED")
            from .crewvela_service import handle
            return handle(self,body)
        if path == "goals":
            if getattr(self.host,"personal_space",False) is not True:
                raise Refusal("PERSONAL_SPACE_REQUIRED")
            from .owner_goals import handle
            return handle(self,body)
        if path == "snapshots":
            from .snapshot_selection import handle
            result = handle(self, body)
            if body is not None:
                self.changed()
            return result
        if path == "approvals":
            return self._approvals(body)
        if path == "incidents":
            from .dialogue_incidents import handle
            return handle(self, body)
        if path == "attention" and body is None:
            from .dialogue_incidents import count_pending
            from .room_context import _rows
            from .channel_desk import count_pending as channels_pending
            if getattr(self.host, "personal_space", False) is not True:
                raise Refusal("PERSONAL_SPACE_REQUIRED")
            book = self.check()
            root = getattr(self.host.workbench, "legacy_source", None)
            with book._db() as db:
                context = sum(bool(row["pending"]) for row in _rows(db))
                incidents = count_pending(db)
                channels, partial = channels_pending(db, root, book)
            if self.check() is not book or getattr(self.host.workbench, "legacy_source", None) != root:
                raise Refusal("DISCUSSION_GRANT_REVOKED")
            extra = {}
            if getattr(self.host.workbench, "approval_inbox", None) is not None:
                try:
                    live = self._approvals()
                    extra["approvals"] = live["breakdown"]["pending"]
                    partial = partial or live["incomplete"] or live["breakdown"]["scanLimited"]
                except store.Conflict:
                    extra["approvals"] = None
                    partial = True
            return dict(version=1, actionAllowed=False, context=context, incidents=incidents,
                        channels=channels, linked=root is not None, partial=partial, **extra)
        if path == "context":
            from .room_context import handle
            return handle(self, body)
        if path == "audit":
            from .member_audit import handle
            return handle(self, body)
        if path == "replay":
            from .orca_replay import handle
            return handle(self, body)
        if path == "lanes":
            if getattr(self.host,"personal_space",False) is not True:
                raise Refusal("PERSONAL_SPACE_REQUIRED")
            from .orca_lanes import handle
            return handle(self,body)
        if path == "evidence":
            from .orca_evidence import handle
            return handle(self, body)
        if path == "funding":
            if isinstance(body,dict) and body.get("op")=="quota":
                if getattr(self.host,"personal_space",False) is not True:
                    raise Refusal("PERSONAL_SPACE_REQUIRED")
                from .quota_access import handle
                return handle(self,body)
            from .funding_view import handle
            return handle(self, body)
        if path == "sources":
            from .source_watch import handle
            return handle(self, body)
        if path == "jobs":
            from .room_jobs import handle
            return handle(self, body)
        if path == "handoffs":
            from .room_handoffs import handle
            return handle(self, body)
        if path == "transfers":
            from .room_transfers import handle
            return handle(self, body)
        if path in ("board", "preferences", "routines", "documents", "lessons"):
            if path == "lessons":
                from .member_lessons import handle
            elif path == "documents":
                from .seat_documents import handle
            elif path == "routines":
                from .member_routines import handle
            elif path == "preferences":
                from .member_preferences import handle
            else:
                from .dialogue_board import handle
            with self.lock:
                self.check()
                result = handle(self, body)
                self.check()
                return result
        if path in ("templates", "activity", "device", "skills", "marks"):
            if path == "templates":
                from .dialogue_templates import handle
            elif path == "device":
                from .dialogue_device import handle
            elif path == "skills":
                from .dialogue_skills import handle
            elif path == "marks":
                from .dialogue_marks import handle
            else:
                from .dialogue_activity import handle
            self.check()
            result = handle(self.host, body)
            self.check()
            return result
        parts = path.split("/")
        if body is None and len(parts) == 2 and parts[0] == "view":
            # Render the room, list and reservations from one authorized snapshot.
            room = parts[1]
            store.check(store.identifier(room))
            with self.lock, self.check()._db() as db:
                result = dict(version=1, actionAllowed=False, room=room, turns=store.turns(db, room),
                              rooms=list(store.listing(db)), usage=self._usage(db))
                self.check()
                return result
        if body is None and len(parts) == 2 and parts[0] == "request":
            store.check(store.identifier(parts[1]))
            with self.check()._db() as db:
                row = db.execute("SELECT room,turn FROM dialogue_turns WHERE id=?", (parts[1],)).fetchone()
                return dict(version=1, actionAllowed=False, room=row[0] if row else None,
                            turn=row[1] if row else None)
        if body is not None:
            if path == "seen":
                with self.check()._db(write=True) as db:
                    return store.acknowledge(db,body)
            if path == "search":
                with self.check()._db() as db:
                    result = store.search(db,body)
                    self.check()
                    return result
            if path == "connection":
                return self._connect(body)
            if path == "work":
                if not hasattr(self.host,"changes") or getattr(self.host,"personal_space",False):
                    raise Refusal("DISCUSSION_GRANT_REQUIRED")
                store.check(set(body) == {"goal","actor"} and isinstance(body["goal"],str)
                            and re.fullmatch(r"g-[0-9a-f]{10}",body["goal"]) and
                            isinstance(body["actor"],str) and body["actor"] in self.profiles())
                self.host._check_goal(body["goal"])
                with self.lock, self.check()._db(write=True) as db:
                    room = store.work_room(db,body["goal"],body["actor"])
                    result = dict(version=1,actionAllowed=False,rooms=list(store.listing(db)),
                                  room=room,usage=self._usage(db),turns=store.turns(db,room))
                    self.host._check_goal(body["goal"])
                    self.check()
                    return result
            if path in ("group", "organize"):
                profiles = self.profiles() if path == "group" else None
                with self.lock, self.check()._db(write=True) as db:
                    if profiles is None:
                        store.organize(db,body)
                    else:
                        store.create_group(db,body,profiles)
                    result = dict(version=1,actionAllowed=False,rooms=list(store.listing(db)),usage=self._usage(db))
                    self.check()
                    return result
            if path == "resolve":
                store.check(set(body) == {"requestId", "room"} and store.identifier(body["requestId"])
                            and store.identifier(body["room"]))
                # Serialize against delayed delivery. If the POST never landed,
                # permanently prevent that particular request arriving afterwards.
                with self.check()._db(write=True) as db:
                    row = db.execute("SELECT room FROM dialogue_turns WHERE id=?", (body["requestId"],)).fetchone()
                    store.check(not row or row[0] == body["room"])
                    if not row:
                        db.execute("INSERT OR IGNORE INTO dialogue_void VALUES(?)", (body["requestId"],))
                    return dict(version=1, actionAllowed=False, registered=bool(row))
            elif path == "stop":
                store.check(set(body) == {"requestId"} and store.identifier(body["requestId"]))
                with self.check()._db(write=True) as db:
                    store.interrupt(db, body["requestId"])
            else:
                store.check(not path)
                group_brief = body.get("mode")=="brief" and body.get("kind")=="group"
                if (group_brief or body.get("mode")=="roundtrip" or "document" in body or "lesson" in body) and getattr(self.host, "personal_space", False) is not True:
                    raise Refusal("PERSONAL_SPACE_REQUIRED")
                profiles = self.profiles()
                with self.lock, self.check()._db(write=True) as db:
                    budget = self._usage(db)
                    wake = store.append(db, body, profiles, budget, describe,
                                        check_models=self._verify_models if self.model else None)
                    self.check()
                if wake:
                    self.wake.set()
                path = body["room"]
        with self.lock, self.check()._db() as db:
            result = dict(version=1, actionAllowed=False, usage=self._usage(db))
            if body is not None and "mode" in body and "requestId" in body:
                registered = db.execute("SELECT room,turn FROM dialogue_turns WHERE id=?",
                                        (body["requestId"],)).fetchone()
                store.check(registered and registered[0] == body["room"])
                result["receipt"] = dict(requestId=body["requestId"],room=registered[0],turn=registered[1])
            if path == "stop" or not path or body is not None:
                result["rooms"] = list(store.listing(db))
            if path and path != "stop":
                room = path.split("/")[0]
                store.check(store.identifier(room))
                before = None
                if body is None and len(parts) != 1:
                    store.check(len(parts) == 2 and parts[1].isascii() and parts[1].isdigit()
                                and len(parts[1]) <= 15 and int(parts[1]) > 0)
                    before = int(parts[1])
                result["room"] = room
                result["turns"] = store.turns(db, room, before=before)
            self.check()
            return result

    def _take(self):
        if self.interrupted.is_set():
            with self.lock:
                self._reconcile()
        with self.check()._db(write=True) as db:
            row = db.execute("""SELECT j.job,j.turn,j.profile,t.room,t.turn,j.model,t.mode
                FROM dialogue_work j JOIN dialogue_turns t ON j.turn=t.id
                WHERE j.status='queued' ORDER BY j.job LIMIT 1""").fetchone()
            if not row:
                return None
            job, key, raw, room, number, chosen, mode = row
            if self.root and (not chosen or chosen not in (self.model, self.allowed_alternate)):
                store.interrupt(db, key)
                return False
            person = loads(raw)
            if self.profiles().get(person["id"]) != person:
                store.interrupt(db, key)
                return False
            personal = getattr(self.host, "personal_space", False) is True
            if mode=="roundtrip":
                from .auto_handoffs import may_start
                if not personal or not may_start(self,db,key,room,person):
                    store.interrupt(db,key)
                    return False
            context = _context(db, room, key, number, person, personal=personal)
            if mode=="roundtrip":
                # Keep both identities pinned even while the other member is responding.
                context["_handoff"] = [loads(row[0]) for row in db.execute(
                    "SELECT profile FROM dialogue_work WHERE turn=? ORDER BY job", (key,))]
            if chosen and chosen == self.allowed_alternate:
                context["_alternate"] = True
            if personal:
                from .member_preferences import answer_depth, guidance
                from .seat_documents import material
                depth = answer_depth(db, person)
                if depth != "auto":
                    context["answer_depth"] = depth
                style = guidance(db, person)
                if style:
                    context["preference"] = style
                from . import member_lessons
                if member_lessons.bound(db,key):
                    lesson=member_lessons.material(db,key,person,self.check())
                    if not lesson:
                        store.interrupt(db,key)
                        return False
                    context["lesson"]=lesson
                else:
                    document = material(db, key, person)
                    if document:
                        context["document"] = document
            db.execute("UPDATE dialogue_work SET status='running' WHERE job=?", (job,))
            return job, key, person, context, room

    def _respond(self, job, key, person, context, room):
        from .dialogue_inference import answer

        team = context.pop("_handoff", None)
        another = context.pop("_alternate", False)
        root = self.alternate_root if another else self.root
        fingerprint = self.alternate_fingerprint if another else self.fingerprint

        def lesson_valid(db):
            if not context.get("lesson"):
                return True
            from .member_lessons import material
            return material(db,key,person,self.check()) == context["lesson"]

        def handoff_valid(db):
            if team is None:
                return True
            from .auto_handoffs import may_start
            return may_start(self,db,key,room,person,running=True)

        def current():
            if self.interrupted.is_set() or not self.model or (another and not self.allowed_alternate):
                return False
            profiles = self.profiles()
            if any(profiles.get(p["id"]) != p for p in (team or [person])):
                return False
            with self.check()._db() as db:
                return lesson_valid(db) and db.execute("SELECT status FROM dialogue_work WHERE job=?", (job,)).fetchone() == ("running",)

        try:
            if team is not None:
                with self.check()._db() as db:
                    store.check(handoff_valid(db))
            threads = self.threads
            reply = answer(root, fingerprint=fingerprint, bot=person, current=current, threads=threads, **context)
            reply["threads"] = threads
            store.check(current())
        except Exception:
            # Unknown consumption remains charged. A synthesis must not invent missing replies.
            with self.check()._db(write=True) as db:
                store.interrupt(db, key)
            return
        with self.check()._db(write=True) as db:
            if not lesson_valid(db) or not handoff_valid(db):
                store.interrupt(db,key)
                return
            at = store.now()
            saved = db.execute("""UPDATE dialogue_work SET status='answered',result=?,finished=?
                WHERE job=? AND status='running'""", (store.encode(reply), at, job)).rowcount
            if saved:
                db.execute("INSERT INTO dialogue_unread(job) VALUES(?)",(job,))
                db.execute("UPDATE dialogue_rooms SET updated=? WHERE id=?", (at, room))
        if saved and getattr(self.host, "personal_space", False) is True:
            from .room_context import after_answer
            after_answer(self, room, job)

    def _run(self):
        while not self.stopping.is_set():
            self.wake.wait()
            self.wake.clear()
            try:
                while not self.stopping.is_set():
                    row = self._take()
                    if row is None:
                        break
                    self.changed()
                    if row:
                        self._respond(*row)
                        self.changed()
            except Exception:
                self.interrupted.set()
                try:
                    with self.lock:
                        self._reconcile()
                except Exception:
                    pass  # start() must settle first on the next authorized request.


@contextmanager
def opened(host):
    if not hasattr(host, "deliberations") or host.rehearsal:
        yield
        return
    service = Dialogue(host, **getattr(host, "chat_config", {}))
    host.dialogue = service
    try:
        if getattr(host, "personal_space", False) is True:
            from .member_routines import Scheduler
            service.routines = Scheduler(service)
            service.routines.start()
        yield
    finally:
        service.close()
        del host.dialogue


def dispatch(host, path, body):
    service = getattr(host, "dialogue", None)
    if not service or service.host is not host:
        raise Refusal("DISCUSSION_GRANT_REQUIRED")
    try:
        result = service.handle(path, body)
        if body is not None and (
            path in ("", "group", "organize", "work", "stop", "connection", "seen")
            or path=="feishu" and isinstance(body,dict) and body.get("action") in ("prepare","revoke")
            or path=="goals" and body.get("op") in ("start","stop","accept","check","withdraw","retire","prefer","clear","resetDefault","propose","learn")
            or path in ("board", "preferences", "routines", "marks", "transfers", "documents", "lessons") and "requestId" in body
        ):
            service.changed()
        return 200, result, "json"
    except store.Conflict as error:
        return 409, dict(error=str(error), actionAllowed=False), "json"
