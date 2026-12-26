"""Scope-first context compilation. The host owns content, this index owns invalidation."""
from contextlib import closing
from pathlib import Path
import sqlite3
import time
from batch2_protocol import Port, Refusal, digest


class Memory(Port):
    role = "F"
    required = ("resolve", "store", "policy")

    def __init__(self, root, deps):
        super().__init__(root, deps)
        Path(root).mkdir(exist_ok=True, parents=True)
        self.path = Path(root) / "context-index.sqlite"
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS contexts(ref TEXT PRIMARY KEY, binding TEXT, signature TEXT,
                  body_hash TEXT, chars INTEGER, invalid INTEGER DEFAULT 0);
                CREATE INDEX IF NOT EXISTS reuse ON contexts(binding,signature,invalid);
                CREATE TABLE IF NOT EXISTS sources(domain TEXT, source TEXT, context TEXT,
                  PRIMARY KEY(domain,source,context));
                CREATE TABLE IF NOT EXISTS withdrawn(domain TEXT, source TEXT, PRIMARY KEY(domain,source));
            """)

    def run(self, op, key, data):
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute("BEGIN IMMEDIATE" if op != "validate" else "BEGIN")
            if op == "revoke":
                authority = self.deps["resolve"](data["authority_ref"])
                src = data["source_ref"]
                if authority != dict(kind="revoke", key=key, source_ref=src):
                    raise Refusal("NOT_AUTHORIZED")
                domain = key["org_id"]
                db.execute("INSERT OR IGNORE INTO withdrawn VALUES(?,?)", (domain,src))
                refs = [r[0] for r in db.execute(
                    "SELECT context FROM sources WHERE domain=? AND source=? ORDER BY context", (domain,src))]
                db.executemany("UPDATE contexts SET invalid=1 WHERE ref=?", [(r,) for r in refs])
                return dict(invalidated_refs=refs)
            try:
                return self.compile(db, key, data, op)
            except (Refusal, KeyError):
                if op == "validate":
                    return dict(valid=False)
                raise

    def compile(self, db, key, data, op):
        dimensions = {x:data[x] for x in ("member_id","purpose","assignment_ref","policy_version")}
        grant = self.deps["policy"](key.copy(), dimensions.copy())
        if (not grant or grant["key"] != key or grant["binding"] != dimensions
                or grant["expires"] <= time.time()):
            raise Refusal("NOT_AUTHORIZED")
        binding = digest([key, dimensions, grant["epoch"], grant["runtime_id"], grant["model_id"]])
        if op == "validate":
            ref = data["context_ref"]
            row = db.execute("SELECT signature,body_hash FROM contexts WHERE ref=? AND binding=? AND invalid=0",
                             (ref,binding)).fetchone()
            if not row:
                return dict(valid=False)
            ctx = self.deps["resolve"](ref)
            if digest(ctx) != row[1]:
                return dict(valid=False)
            candidates = ctx["source_refs"]
        else:
            candidates = data["material_refs"]
        catalog = grant["sources"]  # authorized metadata only, no body retrieval yet
        selected = sorted(set(candidates) & set(catalog), key=lambda x:(not catalog[x]["required"],x))
        mandatory = {r for r,m in catalog.items() if m["required"]}
        if not mandatory.issubset(selected):
            raise Refusal("MISSING_REQUIRED")
        eligible, lineage = [], set()
        for src in selected:
            m = catalog[src]
            parents = {src, *m["ancestors"]}  # transitive, supplied by the trusted compiler
            if (m["expires"] <= time.time() or m["conflict"] is not False
                    or (m["domain"] == "preference" and m["origin"] != "explicit")
                    or any(db.execute("SELECT 1 FROM withdrawn WHERE domain=? AND source=?",
                           (key["org_id"], p)).fetchone() for p in parents)):
                if src in mandatory or op == "validate":
                    raise Refusal("SOURCE_INVALID")
                continue
            eligible.append(src)
            lineage.update(parents)
        def signature(refs):
            return digest([[src, catalog[src]] for src in refs])
        if op == "validate":
            return dict(valid=eligible == candidates and row[0] == signature(eligible))
        limit = data["max_chars"]
        cached = db.execute("""SELECT ref,chars FROM contexts WHERE binding=? AND signature=?
            AND invalid=0 AND chars<=?""", (binding,signature(eligible),limit)).fetchone()
        if cached:
            return dict(context_ref=cached[0], source_refs=eligible, chars=cached[1], cache_hit=True)
        parts, refs, chars = [], [], 0
        for src in eligible:
            source = self.deps["resolve"](src)
            if digest(source) != catalog[src]["digest"] or not isinstance(source["text"], str):
                raise Refusal("SOURCE_CHANGED")
            value = source["text"]
            cost = len(value) + bool(parts)
            if chars + cost > limit:
                if src in mandatory:
                    raise Refusal("REQUIRED_TOO_LARGE")
                continue
            parts.append(value)
            chars += cost
            refs.append(src)
        ctx = dict(binding=binding, source_refs=refs, text="\n".join(parts), signature=signature(refs))
        ref = self.deps["store"]("context", ctx)
        db.execute("INSERT OR IGNORE INTO contexts VALUES(?,?,?,?,?,0)",
                   (ref,binding,signature(refs),digest(ctx),chars))
        db.executemany("INSERT OR IGNORE INTO sources VALUES(?,?,?)",
                       [(key["org_id"],p,ref) for p in lineage])
        return dict(context_ref=ref,source_refs=refs,chars=chars,cache_hit=False)


def build_port(*, root, deps):
    return Memory(root, deps)
