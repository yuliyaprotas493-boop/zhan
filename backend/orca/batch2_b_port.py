"""One durable grant per invocation, all resource lines bound to the same lease."""
from batch2_protocol import digest, Port, Refusal
from miniswe_adapter.budget_ledger import BudgetLedger, usage_counts
from miniswe_adapter.budget_ledger_ops import settle_in_tx
from miniswe_adapter.resource_vector import ordered, read


def _state_of(row):
    if row is None:
        return "absent"
    status = row["status"]
    dispatch = row["dispatch_state"] or "reserved_unsent"
    if status in ("cancelled", "reconciled_unused"):
        return "released"
    if status == "settled" and not row["pending"] and not row["conflict"]:
        return "settled"
    if status in ("unknown", "charged_after_crash") or (status == "settled" and row["pending"]) or row["conflict"]:
        return "held"
    if status == "active" and dispatch == "dispatched":
        return "sending"
    if status == "active":
        return "reserved"
    return "held"


class BudgetPort(Port):
    role = "B"
    required = ()

    def __init__(self, root, deps):
        super().__init__(root, deps)
        self.cap = deps.get("token_cap")
        self.ledger = BudgetLedger(root, token_cap=self.cap)
        with self.ledger._transaction() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS port_bindings (
                reservation_id TEXT PRIMARY KEY, invocation_id TEXT NOT NULL, request_hash TEXT,
                revision INTEGER, control_lease_id TEXT, epoch INTEGER)""")

    def handle(self, message):
        result = super().handle(message)
        if result["code"] in ("ID_CONFLICT", "ALREADY_MARKED", "RECEIPT_CONFLICT"):
            result["status"] = "conflict"
        return result

    def run(self, op, k, d):
        inv = k["invocation_id"]
        if op == "reserve":
            if set(d) != {"resources","request_hash"}:
                raise Refusal("INVALID_CONTRACT")
            rows = ordered(d["resources"])
            if type(self.cap) is not int:
                raise Refusal("NOT_CONFIGURED")
            if not rows or any(r["amount"] is None or r["amount"] >= 2**63 for r in rows):
                raise Refusal("COST_UPPER_BOUND_UNAVAILABLE")
            tokens = [r for r in rows if r["unit"] == "tokens"]
            total = sum(r["amount"] for r in tokens)
            ok, info = self.ledger.reserve(total, self.cap, invocation=inv, request_hash=d["request_hash"],
                pool=tokens[0]["pool_id"] if tokens else "execution", goal_id=k["goal_id"],
                vector=(k, d["request_hash"], rows, self.deps.get("resource_caps", {})))
            if not ok and info["reason"] not in ("duplicate_invocation", "invocation_conflict"):
                raise Refusal("BUDGET_EXHAUSTED")
        with self.ledger._transaction(read=True) as c:
            row = c.execute("""SELECT l.*,s.scope_hash FROM leases l LEFT JOIN resource_scope s
                               USING(lease_id) WHERE invocation=?""", (inv,)).fetchone()
            if row is None:
                if op == "lookup":
                    return dict(state="absent", reservation_id=None, usage=None)
                raise Refusal("NOT_FOUND")
            lid = row["lease_id"]
            state = _state_of(row)
            if row["scope_hash"] != digest(k) or d.get("reservation_id", lid) != lid:
                raise Refusal("ID_CONFLICT")
            booked = read(c, lid)
            if op == "lookup":
                return dict(state=state, reservation_id=lid,
                            usage=read(c, lid, True) if state == "settled" else None)
            if op == "reserve":
                if booked != rows or row["request_hash"] != d["request_hash"] or state != "reserved":
                    raise Refusal("ID_CONFLICT")
                return dict(state=state, reservation_id=lid)
        if op == "mark_sending":
            grant = self.ledger.mark_dispatched(lid, binding=(k["revision"], digest(d["control_lease_id"]), d["epoch"]))
            if not grant.get("ok"):
                raise Refusal(grant.get("code") or "NOT_SENDABLE")
            return dict(state="sending")
        if op == "hold":
            if state == "held" or self.ledger.mark_unknown(lid, reason=d["reason"]).get("ok"):
                return dict(state="held")
            raise Refusal("NOT_HOLDABLE")
        resolve = self.deps.get("resolve")
        if not callable(resolve):
            raise Refusal("NOT_CONFIGURED")
        if op == "release":
            proof = resolve(d["unsent_proof_ref"])
            if proof != dict(kind="unsent", key=k, reservation_id=lid):
                raise Refusal("NOT_UNSENT")
            if self.ledger.cancel_unsent(lid, reason=d["unsent_proof_ref"]).get("cancelled"):
                return dict(state="released")
            raise Refusal("NOT_UNSENT")
        receipt = resolve(d["receipt_ref"])
        if (state not in ("sending", "held", "settled") or receipt["kind"] != "receipt"
                or receipt["key"] != k or receipt["request_hash"] != row["request_hash"]
                or not isinstance(receipt["provider_id"], str) or not receipt["provider_id"].strip()
                or digest(receipt["usage"]) != digest(d["usage"])):
            raise Refusal("INVALID_RECEIPT")
        usage = ordered(d["usage"])
        if len(usage) != len(booked) or any(
                r["amount"] is None or dict(b, amount=r["amount"]) != r for b,r in zip(booked, usage)):
            if state == "settled":
                raise Refusal("RECEIPT_CONFLICT")
            self.ledger.mark_unknown(lid, reason="usage_unknown")
            return dict(state="held")
        total = sum(r["amount"] for r in usage if r["unit"] == "tokens")
        counts = usage_counts({"total_tokens": total})
        if not counts:
            raise Refusal("INVALID_USAGE")
        with self.ledger._transaction() as c:
            result = settle_in_tx(c, lid, counts, receipt["provider_id"], None, digest(receipt), None, None)
            if result.get("settled") and not result.get("reason"):
                c.executemany("UPDATE resource_lines SET actual=? WHERE lease_id=? AND pool_id=? AND unit=?",
                    [(r["amount"],lid,r["pool_id"],r["unit"]) for r in usage])
        if result.get("reason") == "receipt_conflict":
            raise Refusal("RECEIPT_CONFLICT")
        if result.get("settled") or result.get("reason") == "duplicate_receipt":
            return dict(state="settled")
        raise Refusal("NOT_SETTLED")


def build_port(*, root, deps):
    return BudgetPort(root, deps)
