"""Internal v1 helpers. No authority or storage of their own."""
import hashlib
import json
from stage_e.batch2_host import VERSION, accepts, SCOPE


def digest(obj):
    def check(value):
        if type(value) is dict and all(type(k) is str for k in value):
            for v in value.values():
                check(v)
        elif type(value) is list:
            for v in value:
                check(v)
        elif value is not None and type(value) not in (int, str, bool):
            raise ValueError("invalid JSON value")
    check(obj)
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def scope(k):
    return {x: k[x] for x in SCOPE}


class Refusal(Exception):
    pass


class Port:
    def __init__(self, root, deps):
        self.root, self.deps = root, deps

    def handle(self, message):
        m = message if isinstance(message, dict) else {}
        out = dict(v=VERSION, op=m.get("op"), key=m.get("key"), data={})
        if not accepts(self.role, m):
            return dict(out, status="denied", code="INVALID_CONTRACT")
        try:
            if not all(callable(self.deps.get(x)) for x in self.required):
                raise Refusal("NOT_CONFIGURED")
            result = self.run(m["op"], m["key"], m["data"])
            return dict(out, status="ok", code="OK", data=result)
        except Refusal as e:
            return dict(out, status="denied", code=str(e))
        except Exception:
            if self.role == "A":
                return dict(out, status="unknown", code="OUTCOME_UNKNOWN")
            return dict(out, status="denied", code="INVALID_REFERENCE")
