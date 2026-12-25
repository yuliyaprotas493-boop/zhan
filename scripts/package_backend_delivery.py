#!/usr/bin/env python3
"""Build a localhost-only backend delivery tarball outside the git tree."""
from __future__ import annotations

import io
import os
import shutil
import tarfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUT = Path(os.environ.get("STAGE_F_DELIVERY_DIR", "/workspace/stage-f-delivery"))
NAME = os.environ.get("STAGE_DELIVERY_NAME", "gong-cheng-kong-zhi-tai-backend-candidate")

SCRIPTS = {
"start.sh": r'''#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
PORT=${PORT:-18766}
HOST=127.0.0.1
DATA=${STAGE_F_PACKAGE_DATA:-$ROOT/data}
mkdir -p "$DATA" "$ROOT/logs" "$ROOT/run"
PIDFILE=$ROOT/run/goal-web.pid
if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
  echo "already running pid $(cat "$PIDFILE")"
  exit 0
fi
CFG=$ROOT/run/config.json
python3 - "$CFG" "$DATA" <<'PY'
import json, sys
from pathlib import Path
cfg, data = sys.argv[1], Path(sys.argv[2])
Path(cfg).write_text(json.dumps({"version": 1, "db": str(data / "goals.sqlite3"), "dataDir": str(data), "goals": []}))
PY
cd "$ROOT/backend/orca"
env -u STAGE_E_TEST_API_KEY CONSOLE_DATA_DIR="$DATA" \
  nohup python3 goal_web.py "$CFG" --port "$PORT" > "$ROOT/logs/goal-web.log" 2>&1 &
echo $! > "$PIDFILE"
echo "started pid $(cat "$PIDFILE") http://$HOST:$PORT"
''',
"stop.sh": r'''#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
PIDFILE=$ROOT/run/goal-web.pid
if [ -f "$PIDFILE" ]; then
  kill "$(cat "$PIDFILE")" 2>/dev/null || true
  rm -f "$PIDFILE"
  echo stopped
else
  echo not running
fi
''',
"status.sh": r'''#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
PORT=${PORT:-18766}
PIDFILE=$ROOT/run/goal-web.pid
if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
  echo "running pid $(cat "$PIDFILE")"
else
  echo stopped
  exit 1
fi
python3 - "$PORT" <<'PY'
import sys, urllib.request
port = sys.argv[1]
with urllib.request.urlopen("http://127.0.0.1:%s/api/stage-e/health" % port, timeout=5) as r:
    print("health", r.status, r.read().decode()[:200])
PY
''',
"backup.sh": r'''#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
DATA=${STAGE_F_PACKAGE_DATA:-$ROOT/data}
DEST=${1:-$ROOT/backups}
mkdir -p "$DEST"
STAMP=$(date +%Y%m%d-%H%M%S)
OUT=$DEST/backup-$STAMP.tar.gz
tar -C "$DATA" -czf "$OUT" .
echo "$OUT"
''',
"restore.sh": r'''#!/bin/sh
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
DATA=${STAGE_F_PACKAGE_DATA:-$ROOT/data}
SRC=${1:-}
if [ -z "$SRC" ] || [ ! -f "$SRC" ]; then
  echo "usage: restore.sh <backup.tar.gz>" >&2
  exit 2
fi
PIDFILE=$ROOT/run/goal-web.pid
if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
  echo "stop the service before restore" >&2
  exit 2
fi
mkdir -p "$DATA"
find "$DATA" -mindepth 1 -maxdepth 1 -exec rm -rf {} +
tar -C "$DATA" -xzf "$SRC"
echo restored
''',
}


def skip(path: Path) -> bool:
    parts = set(path.parts)
    if "__pycache__" in parts or ".git" in parts:
        return True
    if "target" in parts and path.name not in ("gen-runtime", "genkernel", "console-core"):
        return True
    return False


def add_tree(tar: tarfile.TarFile, src: Path, arc_prefix: str) -> None:
    for p in sorted(src.rglob("*")):
        if not p.is_file() or skip(p.relative_to(src)):
            continue
        if "target" in p.parts and p.name not in ("gen-runtime", "genkernel", "console-core"):
            continue
        tar.add(p, arcname=str(Path(arc_prefix) / p.relative_to(src)))


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    dest = OUT / (NAME + ".tar.gz")
    with tarfile.open(dest, "w:gz") as tar:
        add_tree(tar, REPO / "backend", NAME + "/backend")
        for rel in ("docs/size-ratchet.json", "docs/stage-f/api-contract.md", "docs/stage-f/deployment-and-ops.md"):
            p = REPO / rel
            if p.is_file():
                tar.add(p, arcname=NAME + "/" + rel)
        stage_g_docs = REPO / "docs" / "stage-g"
        if stage_g_docs.is_dir():
            add_tree(tar, stage_g_docs, NAME + "/docs/stage-g")
        lock = REPO / "backend/miniswe_adapter/miniswe_requirements.lock"
        tar.add(lock, arcname=NAME + "/requirements.txt")
        for name, text in SCRIPTS.items():
            data = text.encode()
            info = tarfile.TarInfo(NAME + "/bin/" + name)
            info.size = len(data)
            info.mode = 0o755
            tar.addfile(info, io.BytesIO(data))
    print(dest)


if __name__ == "__main__":
    main()
