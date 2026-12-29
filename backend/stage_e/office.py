"""A project session is read-only for governance unless explicitly granted on first launch."""
import json
import os

from batch2_protocol import Refusal
from members.office import office, change_office


def _gate(host, authority, stop_marker):
    """Recheck the published grant and its own revocation before every access."""
    sealed = json.loads(json.dumps(authority))
    root = host.root.parent

    def allowed():
        host.plan(host.roster_ref)
        path = root / "authority.json"
        if (os.path.lexists(root / stop_marker) or path.is_symlink()
                or not path.is_file() or json.loads(path.read_bytes()) != sealed):
            raise Refusal("OWNER_GRANT_REVOKED")
        return True
    return allowed


def bind_office(host, authority):
    if authority.get("manageSeats") == host.scope:
        host.check_office_grant = _gate(host, authority, "GOVERNANCE_REVOKED")


def bind_discussions(host, authority, *, create):
    if authority.get("deliberations") == host.scope:
        from .deliberations import Deliberations
        host.check_discussion_grant = _gate(host, authority, "DELIBERATIONS_REVOKED")
        host.deliberations = Deliberations(host, create=create)


def member_profile(host, mid):
    from .member_activity import member_activity
    profile = member_activity(host, mid)
    profile["office"] = None
    if hasattr(host, "check_office_grant"):
        try:
            host.check_office_grant()
            db = host.ports["C"].target.registry(host.scope["org_id"])
            projection = office(db, mid)
            host.check_office_grant()
            profile["office"] = projection
        except Refusal:
            profile['office'] = None  # Governance can be withdrawn separately from project access.
    host.plan(host.roster_ref)
    return profile


def mandate(host, mid, body):
    if not hasattr(host, "check_office_grant"):
        raise Refusal("OWNER_GRANT_REQUIRED")
    host.check_office_grant()
    db = host.ports["C"].target.registry(host.scope["org_id"])
    return change_office(db, mid, body, authorize=host.check_office_grant)
