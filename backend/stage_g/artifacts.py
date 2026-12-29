"""Stage G shared artifact store: content-addressed copies with SHA-256, producer seat and provenance."""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

PREVIEW_BYTES = 2048
SKIP = {".git", "__pycache__", "node_modules", "target"}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def tree_hashes(root: Path) -> dict[str, str]:
    out = {}
    root = Path(root)
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root)
        if any(part in SKIP for part in rel.parts) or p.suffix in (".pyc", ".pyo"):
            continue
        if p.is_symlink():
            out[rel.as_posix()] = "symlink"
        elif p.is_file():
            out[rel.as_posix()] = sha256_bytes(p.read_bytes())
    return out


def diff_trees(before: dict[str, str], after: dict[str, str]) -> dict[str, list[str]]:
    return {"added": sorted(k for k in after if k not in before),
            "modified": sorted(k for k in after if k in before and before[k] != after[k]),
            "deleted": sorted(k for k in before if k not in after)}


class ArtifactStore:
    def __init__(self, org_dir: Path):
        self.dir = Path(org_dir) / "artifacts"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.index = self.dir / "index.jsonl"

    def put_bytes(self, name: str, data: bytes, *, seat_id: str, kind: str, provenance: dict | None = None) -> dict:
        digest = sha256_bytes(data)
        blob = self.dir / digest
        if not blob.exists():
            tmp = blob.with_name(digest + ".tmp")
            tmp.write_bytes(data)
            os.replace(tmp, blob)
        try:
            preview = data[:PREVIEW_BYTES].decode("utf-8")
            binary = False
        except UnicodeDecodeError:
            preview, binary = None, True
        rec = {"name": name, "sha256": digest, "bytes": len(data), "producerSeat": seat_id, "kind": kind,
               "at": round(time.time(), 3), "provenance": provenance or {}, "binary": binary,
               "preview": preview, "previewTruncated": len(data) > PREVIEW_BYTES}
        with open(self.index, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return rec

    def put_file(self, path: Path, *, seat_id: str, kind: str, name: str | None = None,
                 provenance: dict | None = None) -> dict:
        return self.put_bytes(name or Path(path).name, Path(path).read_bytes(), seat_id=seat_id, kind=kind,
                              provenance=provenance)

    def capture_changes(self, candidate: Path, changes: dict[str, list[str]], *, seat_id: str,
                        provenance: dict | None = None) -> list[dict]:
        recs = []
        for rel in changes.get("added", []) + changes.get("modified", []):
            p = Path(candidate) / rel
            if p.is_file() and not p.is_symlink():
                recs.append(self.put_file(p, seat_id=seat_id, kind="candidate_change", name=rel,
                                          provenance=provenance))
        for rel in changes.get("deleted", []):
            recs.append({"name": rel, "sha256": None, "producerSeat": seat_id, "kind": "candidate_deletion",
                         "at": round(time.time(), 3), "provenance": provenance or {}})
            with open(self.index, "a", encoding="utf-8") as f:
                f.write(json.dumps(recs[-1], ensure_ascii=False) + "\n")
        return recs

    def list(self) -> list[dict]:
        if not self.index.exists():
            return []
        return [json.loads(x) for x in self.index.read_text(encoding="utf-8").splitlines() if x.strip()]

    def verify(self) -> dict:
        bad = []
        for rec in self.list():
            if rec.get("sha256") and sha256_bytes((self.dir / rec["sha256"]).read_bytes()) != rec["sha256"]:
                bad.append(rec["name"])
        return {"ok": not bad, "corrupt": bad, "count": len(self.list())}
