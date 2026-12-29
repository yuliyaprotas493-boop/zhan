set -e
T=$(mktemp -d)
export T
git archive a3ec0a5 backend docs/batch2 | tar -x -C "$T"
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
cmp "$T/old" "$T/new" && echo "R8 -> R9 same created_at PASS"
