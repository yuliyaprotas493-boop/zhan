"""Owner-selected text only. Templates never read rooms or enqueue work."""
from batch2_protocol import digest

from .dialogue_store import check, identifier, now

_INVALID = "请核对模板和要做的操作。"
_CHANGED = "模板已更新，请返回列表重新读取。"


def _validate(body):
    check(isinstance(body, dict) and identifier(body.get("id")), _INVALID)
    action = body.get("action")
    check(action in ("create", "edit", "archive", "restore"), _INVALID)
    fields = {"action", "id"}
    if action != "create":
        version = body.get("revision")
        check(type(version) is int and 1 <= version < 2**53, _INVALID)
        fields.add("revision")
    if action in ("create", "edit"):
        title, text = body.get("title"), body.get("text")
        check(isinstance(title, str) and 0 < len(title) <= 56 and title.strip() == title
              and all(ord(c) >= 32 and not 0xD800 <= ord(c) <= 0xDFFF for c in title),
              "请填写 1 至 56 字的单行标题。")
        check(isinstance(text, str) and 0 < len(text) <= 1200 and text.strip()
              and all(c in "\n\r\t" or ord(c) >= 32 and not 0xD800 <= ord(c) <= 0xDFFF for c in text),
              "请填写 1 至 1200 字的模板正文。")
        fields.update(("title", "text"))
    check(set(body) == fields, _INVALID)


def _change(db, body):
    action, key = body["action"], body["id"]
    if action == "create":
        # Retain the original binding after edits and archive/restore cycles.
        binding = digest(body)
        previous = db.execute("SELECT binding FROM dialogue_templates WHERE id=?", (key,)).fetchone()
        if previous:
            check(previous[0] == binding, "这次保存已用于另一个模板，请核对列表。")
        else:
            db.execute("""INSERT INTO dialogue_templates(id,binding,title,text,revision,archived,updated)
                          VALUES(?,?,?,?,1,0,?)""", (key, binding, body["title"], body["text"], now()))
        return

    # Only restore may touch an archived template. Compare the caller's version
    # in the same statement that advances it.
    match = (key, body["revision"], action == "restore")
    if action == "edit":
        result = db.execute("""UPDATE dialogue_templates SET title=?,text=?,updated=?,revision=revision+1
                               WHERE id=? AND revision=? AND archived=?""",
                            (body["title"], body["text"], now(), *match))
    else:
        result = db.execute("""UPDATE dialogue_templates SET archived=?,updated=?,revision=revision+1
                               WHERE id=? AND revision=? AND archived=?""",
                            (action == "archive", now(), *match))
    check(result.rowcount == 1, _CHANGED)


def handle(host, body):
    result = dict(version=1, actionAllowed=False, templates=[])
    with host.deliberations._db(write=body is not None) as db:
        if body is None:
            if not db.execute("""SELECT 1 FROM sqlite_master
                                 WHERE type='table' AND name='dialogue_templates'""").fetchone():
                return result
        else:
            _validate(body)
            db.execute("""CREATE TABLE IF NOT EXISTS dialogue_templates (
                id TEXT PRIMARY KEY, binding TEXT NOT NULL, title TEXT NOT NULL, text TEXT NOT NULL,
                revision INTEGER NOT NULL, archived INTEGER NOT NULL, updated INTEGER NOT NULL)""")
            _change(db, body)
        rows = db.execute("""SELECT id,title,text,revision,archived FROM dialogue_templates
                             ORDER BY archived,updated DESC,rowid DESC""")
        result["templates"] = [dict(id=key, title=title, text=text, revision=revision, archived=bool(archived))
                               for key, title, text, revision, archived in rows]
    return result
