"""Vector allocation inside the existing lease transaction. No independent balance."""
from batch2_protocol import digest


def init(c):
    c.execute("""CREATE TABLE IF NOT EXISTS resource_lines(
        lease_id TEXT, pool_id TEXT, unit TEXT, amount INTEGER NOT NULL, actual INTEGER,
        PRIMARY KEY(lease_id,pool_id,unit))""")
    c.execute("""CREATE TABLE IF NOT EXISTS resource_scope(
        lease_id TEXT PRIMARY KEY, scope_hash TEXT, request_hash TEXT)""")


def ordered(rows):
    return sorted(rows, key=lambda r: (r["pool_id"], r["unit"]))


def read(c, lid, actual=False):
    col = "actual" if actual else "amount"
    return [dict(r) for r in c.execute(
        f"SELECT pool_id,unit,{col} AS amount FROM resource_lines WHERE lease_id=? ORDER BY pool_id,unit", (lid,))]


def allocate(c, lid, vector):
    key, request, rows, limits = vector
    for r in ordered(rows):
        pool, unit, amount = r["pool_id"], r["unit"], r["amount"]
        cap = limits.get((pool, unit))
        if cap is None and unit == "tokens":
            continue
        if type(cap) is not int or cap < 0:
            return False
        used = c.execute("""SELECT coalesce(sum(COALESCE(actual,amount)),0)
            FROM resource_lines JOIN leases USING(lease_id)
            WHERE pool_id=? AND unit=? AND status NOT IN ('cancelled','reconciled_unused')
            AND (unit!='slots' OR status!='settled' OR pending)""", (pool, unit)).fetchone()[0]
        if used + amount > cap:
            return False
    c.execute("INSERT INTO resource_scope VALUES(?,?,?)", (lid,digest(key),request))
    c.executemany("INSERT INTO resource_lines VALUES(?,?,?,?,NULL)",
                  [(lid,r["pool_id"],r["unit"],r["amount"]) for r in rows])
    return True
