set -e
T=$(mktemp -d)
export T
git archive 7b5b95c backend docs/batch2 bots | tar -x -C "$T"
mkdir "$T/src"; echo item >"$T/src/a"
cat >"$T/open.py" <<'PY'
from stage_e.local_project import open_project
from pathlib import Path
from os import environ
p=Path(environ["T"])
host=open_project(p/"work",p/"src","清单")
db=host.ports["C"].target.registry("local")
print(db.get_member("mem_local_inventory_0")["created_at"])
host.close()
PY
PYTHONPATH="$T/backend" python "$T/open.py" >"$T/old"
find "$T/work" -name registry.sqlite3 -printf '%P\n'
python "$T/open.py" >"$T/new"
cmp "$T/old" "$T/new" && echo "R9 -> R10 same created_at PASS"
python - <<'PY'
from stage_e.local_project import open_project
from stage_e.roster import project_members
from pathlib import Path
from os import environ
p=Path(environ["T"])
for i in range(2):
    host=open_project(p/"work",p/"src","清单")
    try:
        current=project_members(host, charter=True)
        assert len(current["seats"])==7 and all(not s["incumbent"] for s in current["seats"])
        if i:
            assert current == previous
        previous=current
    finally:
        host.close()
print("R10 charter and founder IDs on reopen PASS")
PY
