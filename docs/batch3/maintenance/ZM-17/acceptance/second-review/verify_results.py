"""Compare the recorded observations with the ZM-17 recheck conditions."""
from pathlib import Path
from hashlib import sha256
import ast,json
if not __debug__: raise SystemExit("Run with assertions enabled.")
base=Path(__file__).resolve().parent
release=json.loads((base/"package.json").read_bytes())
assert release["zip_and_installation_files"]==259 and len(release["git_sources"])==9
assert sha256((base/"stop_at_preview.py").read_bytes()).hexdigest()=="af6c58efe135087a3dec918bdffce29c8421fff072d1cf9b433d481a6b3320de"
def read(path):
    first,*lines=(base/path).read_text().splitlines()
    identity=ast.literal_eval(first)
    assert identity["mode"]=="linux-project-v1" and identity["revision"]==release["revision"]
    assert identity["manifestSha256"]==release["manifest_sha256"]
    assert identity["files"]==release["zip_and_installation_files"]
    rows=[json.loads(line) for line in lines]
    grouped={row["case"]:row for row in rows}
    assert len(grouped)==len(rows)
    return grouped
def check(row,**fields):
    for k,v in fields.items():
        assert type(row[k])==type(v) and row[k]==v, (row["case"],k,row[k],v)

prior=read("old13.log")
assert len(prior)==13
for row in prior.values():
    assert row["mandates"]+row["remaining"]==3
check(prior["init-journal"],mandates=1,entries=0,from_note=1,reopen=True,
      withdraw_other=True,submit="rejected/OperationalError")
assert prior["init-journal"]["db_bytes"]>0
check(prior["stop"],mandates=1,unchanged_preview=False,stopped="stopped",
      phase="stopped",journal_orders=1,opening="rejected/Mismatch")
check(prior["init-confirm"],mandates=1,advertises_watch=False,entries=0,has_journal=True,
      journal_orders=0,phase=None,submit="rejected/OSError")
check(prior["previous-term"],mandates=1,receipt_offered=False)
for k in ("init-term","init-project/DELIBERATIONS_REVOKED","init-personal/DELIBERATIONS_REVOKED"):
    check(prior[k],mandates=0,phase=None,journal_orders=0)
    assert prior[k]["submit"].startswith("rejected/")
for k in ("late-term","late-project/DELIBERATIONS_REVOKED","late-personal/DELIBERATIONS_REVOKED",
          "late-project/DEVELOPMENT_REVOKED","late-project/GOVERNANCE_REVOKED"):
    check(prior[k],mandates=1,phase="stopped",journal_orders=1)
    assert prior[k]["submit"].startswith("rejected/")
check(prior["early-project/DEVELOPMENT_REVOKED"],mandates=1,phase="granted",journal_orders=1,
      opening="rejected/ValueError")
extra=read("supplement.log")
assert len(extra)==7
for row in extra.values():
    check(row,mixed_credentials_refused=True)
    count=3-row["remaining"]
    check(row["ledger"],requests=count,development_orders=count,development_pending=0,
          development_retries=int(row["case"]=="stop-and-renew"))
    if row["phase"] is None:
        check(row,watch=False,journal_exists=False,authorized_orders=0)
    else:
        check(row,journal_exists=True,authorized_orders=count)
check(extra["no-receipt"],remaining=1,phase=None,idea_links=2)
check(extra["first-opt-in"],remaining=1,phase="granted",idea_links=2)
check(extra["stop-and-renew"],remaining=2,phase="granted",idea_links=2,stale_refused_before_new_consent=True)
check(extra["pre-publish"],remaining=2,phase=None,idea_links=1,opened_original=True,
      schema_ready_before_failure=True)
for k in ("in-order-project","in-order-personal"):
    check(extra[k],staged_before_revocation=1,phase=None,remaining=3)
check(extra["no-grant-changed"],remaining=2,phase="stopped",idea_links=1,intervening_grant_stopped=True)
print("PASS",release["revision"],"13 replay observations and 7 supplementary observations")
