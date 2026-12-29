"""One approved correction, then independent member learning. No automatic promotion."""
from hashlib import sha256
from batch2_protocol import Refusal, digest


class ProjectLearning:
    def experience(self, key, strategy):
        a = self.active.get()[0].appointment
        if not self.reuse or self.reuse(key.copy(), a.member_id, strategy) is not True:
            return None
        db = self.ports["C"].target.registry(key["org_id"])
        binding = self.resolve(a.appointment_id)
        assignment = db.get_assignment(binding["assignment_id"])
        if (assignment["member_id"] != a.member_id or assignment["project_id"] != key["project_id"]
                or assignment["status"] != "active" or assignment["goal_ref"] != key["goal_id"]
                or assignment["unit_ref"] != key["unit_id"]):
            return None
        return self.confirmed(key, a, strategy)

    def confirmed(self, key, a, strategy, required=None):
        # A released assignment need not be active at final review. Recheck the
        # original experience by ID even if a newer matching method exists.
        db = self.ports["C"].target.registry(key["org_id"])
        binding = self.resolve(a.appointment_id)
        rows = db.list_experiences(a.member_id, key["project_id"], model_id=binding["model_id"])
        return next((row["experience_id"] for row in rows if strategy in row["applies_to"]
                     and row["status"] == "confirmed" and row["outcome"] == "useful"
                     and (required is None or row["experience_id"] == required)), None)

    def rework_evidence(self, key, strategy):
        data = self.workbench.meta(key["goal_id"])["delegation"]
        prior, = (r for r in data["history"] if r["unit_id"] == key["unit_id"]
                  and r["phase"] == "failed")
        bundle = prior["bundle"]
        contract = self.resolve(bundle["contract_ref"])
        old = contract["key"]
        candidate = self.resolve(bundle["candidate_ref"])
        receipt = self.resolve(candidate["receipt_ref"])
        if (prior["settled"] is not True or prior["receiver"].get("retryable") is not True
                or contract["strategy"] != strategy or not contract["can_correct"]
                or old["invocation_id"] != prior["invocation_id"] or receipt["key"] != old
                or receipt["raw"]["receipt_sha256"] != sha256(self.raw(old)).hexdigest()
                or self.authorize_rework(old.copy(), bundle.copy()) is not True):
            raise Refusal("REWORK_DENIED")
        return bundle["candidate_ref"]

    def selection(self, key, job):
        # The strategy matches only an identical authorized recipe, including both
        # source versions, the target digest and the operation, never free-form advice.
        strategy = "project." + digest([self.scope, job])
        retry = self.active.get()[2]["attempt"] == 2
        prior = self.rework_evidence(key, strategy) if retry else None
        exp = self.experience(key, strategy) if "alternate" in job and not retry else None
        use_alternate = retry or exp is not None
        return dict(rework_of=prior, strategy=strategy, experience=exp, corrected=use_alternate,
                    operation=job["op"], can_correct="alternate" in job and not use_alternate,
                    materials=[job["alternate"]] if use_alternate else job["sources"])

    def _retry(self, key, result):
        bundle = result["bundle"]
        contract = self.resolve(bundle["contract_ref"])
        return (contract["can_correct"] and result["verdict"]["machine"] == "fail"
                and "EVIDENCE_FAILED" in result["verdict"]["reasons"]
                and self.authorize_rework is not None
                and self.authorize_rework(key.copy(), bundle.copy()) is True)

    def _method(self, ticket, rec):
        contract = self.resolve(rec["bundle"]["contract_ref"])
        tags = [ticket.capability]
        if contract["corrected"]:
            tags.append(contract["strategy"])
        action = "优先使用已验证的备选材料" if contract["corrected"] else "按获准来源顺序构建隔离候选"
        return dict(applies_to=tags, method=f'{contract["operation"]} 操作中{action}，再次独立核对输出摘要。',
                    conditions="同一项目、成员、操作、材料版本和目标摘要，须重新取得授权。",
                    counterexamples="经验未确认、撤回或输入变更时禁止据此改选。")

    def learn(self, lease, rec, *, retain=None):
        existing = self.resolve(rec["bundle"]["contract_ref"])["experience"]
        if existing:
            return existing
        return super().learn(lease, rec, retain=retain)
