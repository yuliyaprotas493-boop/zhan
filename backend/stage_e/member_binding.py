"""Host-only hook for Stage E unit effects. No member identity comes from HTTP."""
from .handoff import record_stage_e_member_facts


class MemberBinding:
    def __init__(self, port, *, org_id, project_id, select):
        self.port = port
        self.scope = {"org_id": org_id, "project_id": project_id}
        self.select = select

    def before(self, wb, m, uid, invocation):
        if self.scope != m.get("memberScope"):
            raise ValueError("member scope changed")
        auth = m.get("authority") or {}
        revision = max([auth.get("boundPlanRevision") or 1] +
                       [r["planRevision"] for r in auth.get("revisions", [])])
        key = dict(self.scope, goal_id=m["goalId"], revision=revision, unit_id=uid,
                   attempt_id=str(m["attempts"][uid]), invocation_id=invocation)
        grant = self.select(key.copy())
        if not isinstance(grant, dict) or not grant.get("member_id") or type(grant.get("epoch")) is not int:
            raise ValueError("explicit member control required")
        lease = self.port.proof(key, grant)
        # Keep attribution for reconciliation, never persist the live handle.
        m.setdefault("memberEffects", {})[invocation] = dict(
            unit_id=uid, revision=revision, member_id=lease["member_id"],
            assignment_id=lease["assignment_id"], epoch=lease["fence"])
        wb.save(m)
        return self.port.proof(key, grant)

    def after(self, wb, m, uid, invocation, receipt, lease):
        registry = self.port.registry(self.scope["org_id"])
        assignment = lease["assignment_id"]
        summary = {"unitId": uid, "invocationId": invocation, "status": receipt["status"]}
        result = record_stage_e_member_facts(
            wb, {"goalId": m["goalId"], "receipts": {uid: summary}}, registry.path,
            self.scope["project_id"], {uid: assignment}, leases_by_assignment={assignment: lease})
        if len(result["linked"]) != 1:
            raise ValueError("member receipt requires reconciliation")
        m["memberEffects"][invocation]["fact_id"] = result["linked"][0]["fact_id"]
        wb.save(m)
        # A late result is attributable but cannot advance the former controller.
        fact = registry.get_fact(result["linked"][0]["fact_id"])
        if fact["late"] or fact["fence"] != lease["fence"] or fact["member_id"] != lease["member_id"]:
            raise ValueError("late member receipt requires reconciliation")
