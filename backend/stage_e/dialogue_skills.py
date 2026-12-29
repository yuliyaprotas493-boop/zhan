"""Read the repository's published inventory as metadata, never as executable skills."""
from pathlib import Path
import re

from .dialogue_store import check
from .roster import SEATS, bot_id

INDEX = Path(__file__).resolve().parents[2]/"skills"/"INDEX.md"


def _entries(markdown):
    seen = set()
    for line in markdown.splitlines():
        if not line.startswith("|") or "SKILL.md" not in line:
            continue
        cells = [item.strip() for item in line.split("|")[1:-1]]
        check(len(cells)==4)
        name, src, description, binding = cells
        path = src.strip("`")
        check(re.fullmatch(r"[A-Za-z0-9_.-]{1,96}",name) and name not in seen and
              re.fullmatch(r"(?:[A-Za-z0-9_-][A-Za-z0-9_.-]*/)+SKILL\.md",path) and len(description)<=256)
        seen.add(name)
        roles = [] if binding == "—" else [s.strip() for s in binding.split(",")]
        check(set(roles) <= set(SEATS) and len(roles)==len(set(roles)))
        yield dict(key=name,source="skills/"+path,description=description.strip(" /"),
                   actors=[bot_id(s) for s in roles])
    check(seen,"技能目录暂无可读条目。")


def handle(host, body):
    check(body is None, "技能目录仅支持查看。")
    check(not INDEX.is_symlink() and not INDEX.parent.is_symlink() and INDEX.is_file()
          and INDEX.stat().st_size <= 256*1024, "未找到本次安装的技能索引。")
    catalog=list(_entries(INDEX.read_text(encoding="utf-8")))
    return dict(version=1,actionAllowed=False,entries=catalog)
