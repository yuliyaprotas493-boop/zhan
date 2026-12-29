"""Opt-in single-effect dispatcher. Only the trusted host can supply the receiver."""
from batch2_protocol import Port, Refusal, digest, VERSION


def call(ports, key, role, op, **data):
    reply = ports[role].handle(dict(v=VERSION, key=key, op=op, data=data))
    if reply["status"] != "ok":
        raise Refusal(reply["code"])
    return reply["data"]


class Dispatch(Port):
    role = "A"
    required = ("resolve", "store", "receive", "admit")

    def run(self, op, k, d):
        ports = self.deps["ports"]
        order = self.deps["resolve"](d["work_ref"])
        auth = {x:d[x] for x in ("member_id","control_lease_id","epoch")}
        binding = {x:order[x] for x in ("assignment_ref","purpose","policy_version")}
        fields = ("clause_refs","capability","outputs","resources")
        if (order["key"] != k or not all(order[x] for x in fields)
                or not all(isinstance(order[x],list) for x in ("dependencies","inputs","write_set"))
                or not set(order["outputs"]) <= set(order["write_set"])
                or order["member_id"] != auth["member_id"] or order["resources"] != d["resources"]
                or digest([order,d["context_ref"]]) != d["request_hash"]):
            raise Refusal("INVALID_WORK_ORDER")

        def check():
            valid = call(ports,k,"F","validate",member_id=auth["member_id"],
                         context_ref=d["context_ref"],**binding)
            current = call(ports,k,"C","check",**auth)
            if (not valid["valid"] or not current["current"]
                    or self.deps["admit"](k.copy(),d.copy()) is not True):
                raise Refusal("STALE_AUTHORITY")

        check()
        grant = call(ports,k,"B","reserve",resources=d["resources"],request_hash=d["request_hash"])
        rid = grant["reservation_id"]
        try:
            check()
        except Exception:
            # No mark by this caller. A competing sender could already own the lease.
            proof = self.deps["store"]("unsent",dict(kind="unsent",key=k,reservation_id=rid))
            call(ports,k,"B","release",reservation_id=rid,unsent_proof_ref=proof)
            raise
        call(ports,k,"B","mark_sending",reservation_id=rid,
             control_lease_id=auth["control_lease_id"],epoch=auth["epoch"])
        try:
            check()
            ctx = self.deps["resolve"](d["context_ref"])
            actual = self.deps["receive"](k.copy(),order,ctx)
            receipt = dict(kind="receipt",key=k,request_hash=d["request_hash"],raw=actual,
                           provider_id=actual["provider_id"],usage=actual["usage"])
            ref = self.deps["store"]("receipt",receipt)
            if actual["invocation_id"] != k["invocation_id"] or actual["state"] not in ("succeeded","failed"):
                raise ValueError("unconfirmed")
            settled = call(ports,k,"B","settle",reservation_id=rid,receipt_ref=ref,usage=actual["usage"])
            if settled["state"] != "settled":
                raise ValueError("unsettled")
        except Exception:
            ports["B"].handle(dict(v=VERSION,key=k,op="hold",
                data=dict(reservation_id=rid,reason="OUTCOME_UNKNOWN")))
            raise RuntimeError("outcome unknown") from None
        check()
        return dict(state=actual["state"],receipt_ref=ref)
