"""Read a private order back as a performed role, never an appointment or a formal promotion."""
from fractions import Fraction
import json
import re

from batch2_protocol import digest
from .dialogue_math import _CLAIM, _NORMAL, _PART, _expression
from .dialogue_store import check
from .roster import bot_id, SEATS

_SEATS={"hu.1":"hubu","zhongshu.1":"zhongshu-1","li_ritual.1":"libu-li2",
        "xing.1":"xingbu","menxia.1":"menxia"}
_STALE="成员、任务或做法已有变化，请重新核对。"
_IDS=frozenset(bot_id(name) for name in SEATS)


def responsible(seat):
    return bot_id(_SEATS[seat])


def participants(service,seat):
    profiles=service.profiles()
    def member(key):
        mid=responsible(key)
        row=profiles.get(mid)
        check(row and row["status"] in ("candidate","active"),"接手人或审查人已停用，本次不派工。")
        return dict(id=mid,name=row["name"],status=row["status"],duty=digest(row["purpose"]))
    result=dict(author=member(seat),review=member("menxia.1"))
    check(result["author"]["id"]!=result["review"]["id"],_STALE)
    return result


def binding(request,team,source):
    return "v9-team-"+digest(["owner-team-v1",request,team,source])


def save(db,key,team,source):
    # Existing orders remain unassigned. Never infer who performed an old task
    # from today's seat or display name. Only actual calls count as work.
    db.execute("""CREATE TABLE IF NOT EXISTS owner_goal_team (
        id TEXT PRIMARY KEY, team TEXT NOT NULL, source TEXT, withdrawn INTEGER)""")
    db.execute("CREATE INDEX IF NOT EXISTS owner_goal_origin ON owner_goal_team(source)")
    db.execute("INSERT INTO owner_goal_team(id,team,source) VALUES(?,?,?)",
               (key,json.dumps(team,ensure_ascii=False),source))


def exists(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='owner_goal_team'").fetchone()


def attach(db,record):
    grant=record["contract"]["authorizationRef"]
    if not grant.startswith("v9-team-"):
        return record
    row=db.execute("SELECT team,source,withdrawn FROM owner_goal_team WHERE id=?",(record["id"],)).fetchone()
    check(row,_STALE)
    raw,source,withdrawn=row
    team=json.loads(raw)
    check(binding(record["request"],team,source)==grant,_STALE)
    return dict(record,team=team,source=source,withdrawn=withdrawn)


def member_filter(mid):
    check(isinstance(mid,str) and mid in _IDS,_STALE)
    return ("id IN (SELECT id FROM owner_goal_team WHERE json_extract(team,'$.author.id')=? OR "
            "json_extract(team,'$.review.id')=?)",(mid,mid))


def _measured_balance(text):
    """Only generalize the format of two exact and mutually consistent equations."""
    spent=None
    balance=False
    for raw in text.splitlines():
        line=re.sub(r"^[-*•]\s+","",raw.strip()).translate(_NORMAL)
        if len(line)>220 or not (claim:=_CLAIM.fullmatch(line)) or not claim[3]:
            continue
        parts=_PART.findall(claim[1])
        if not 3<=len(parts)<=31 or "".join(parts)!="".join(claim[1].split()):
            continue
        try:
            actual=_expression(parts)
            if actual!=Fraction(claim[2]):
                return False
            if re.match(r"^(?:总)?(?:费用|支出|花费|成本)",line) and actual>0 and any(x in parts for x in ("+","*")):
                if spent is not None and actual!=spent:
                    return False
                spent=actual
            elif line.startswith(("结余","余额")):
                if not spent or balance or len(parts)!=3 or parts[1]!="-" or Fraction(parts[2])!=spent:
                    return False
                balance=True
        except (ValueError,IndexError,ZeroDivisionError):
            return False
    return balance


def pattern(kind,text):
    # Only finite structural hints are eligible. No number, sentence, name,
    # subject, or instruction from a previous task crosses into the next one.
    if kind=="budget" and _measured_balance(text):
        return "先列支出算式，再用预算减去总支出，分行写清结果和金额单位。"
    if kind in ("plan","risk_report"):
        steps=set()
        for line in text.splitlines():
            item=re.match(r"^\s*(?:-(?!\d)|[*•]|[0-9一二三四五六七八九十]+(?:[.．](?!\d)|[、)）]))\s*(.*)$",line)
            if item:
                words="".join(c for c in item[1] if c.isalpha())
                if len(words)>=2:
                    steps.add(words)
        if len(steps)>=2:
            return "把不同风险逐条列出，方便逐项核对。" if kind=="risk_report" else "将行动按先后分条列出，便于逐项检查。"
    if kind=="document" and len([s for s in re.split(r"\n\s*\n",text) if len(s.strip())>=4])>=2:
        return "按段落分开表达不同内容，段间留出空行。"
    return None


def check_format(step,output):
    """Same bounded rule used on both receipts. No inference about success or intent."""
    detected=pattern(step["action"],output)
    return bool(detected and step["instruction"].endswith(" 本人仅本次选用的写法，服从当前要求："+detected))


def method(record,proof,db,session):
    # The caller MUST verify the owner's acceptance against the native ledger
    # before showing or copying a method. Never count an approval as acceptance.
    if (record["state"]!="accepted" or not record["accepted"] or not record.get("team")
            or proof.get("ownerVerified") is not True):
        return None
    text=pattern(proof["step"]["action"],proof["text"])
    if not text:
        return None
    key=record["id"]
    uses,accepted=db.execute("""SELECT count(*),count(CASE WHEN r.state='accepted' THEN 1 END)
        FROM owner_goal_team t JOIN owner_goal_runs r ON t.id=r.id WHERE t.source=?""",(key,)).fetchone()
    data=dict(source=key,author=record["team"]["author"]["id"],kind=proof["step"]["action"],
              text=text,withdrawn=record["withdrawn"],selected=uses,accepted=accepted,formal=False)
    current=selection(db,data["kind"])
    data["preferred"]=current[1]==key
    if not data["withdrawn"]:
        data["seal"]=digest(["owner-method-v2",session,record["request"],record["accepted"],
                             record["receipt"]["attachmentSha256"],text,list(current)])
        data["choiceSeal"]=choice_seal(data,current)
    return data


def _has_registry(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='owner_candidates'").fetchone()


def registration(db,key,proposal=None,docs=None):
    if proposal is not None:
        db.execute("""CREATE TABLE IF NOT EXISTS owner_candidates(
            source TEXT PRIMARY KEY, proposal TEXT NOT NULL, binding TEXT NOT NULL, withdrawn INTEGER)""")
        db.execute("INSERT OR IGNORE INTO owner_candidates VALUES(?,?,?,NULL)",
                   (key,json.dumps(proposal,ensure_ascii=False),digest([key,proposal,docs])))
    if not _has_registry(db):
        return None
    row=db.execute("SELECT proposal,binding,withdrawn FROM owner_candidates WHERE source=?",(key,)).fetchone()
    if row is None:
        return None
    check(row[2] is None,_STALE)
    return key,json.loads(row[0]),row[1]


def registered_id(existing,docs,accepted):
    from datetime import datetime
    from time import time
    from hashlib import sha256
    key,row,binding=existing
    doc=docs["candidate.json"]
    fp=sha256(json.dumps({k:doc[k] for k in ("trigger","fact","lesson","target","scope","expiry","evidence")},
                         ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    stamp=datetime.fromisoformat(row["created_at"])
    check(stamp.tzinfo is not None and accepted//1000<=stamp.timestamp()<=time() and
          binding==digest([key,row,docs]) and row==dict(doc,schema="learning-candidate/v1",
          author_seat=doc["author"],trigger_label="任务收工",relation="新增",status="pending_review",
          fingerprint=fp,id="cand-"+fp[:12],review=None,applied=None,created_at=row["created_at"]),_STALE)
    return row["id"]


def recoverable(db,record):
    """An owner can stop a recorded method even when the old attachment is gone.

    The ledger proves only that a writing preference, use or candidate existed.
    This never authorizes selection, review, signing or a read of the old file.
    """
    if not record.get("team") or record["state"]!="accepted" or record["withdrawn"] is not None:
        return False
    key=record["id"]
    if _has_registry(db) and db.execute("SELECT 1 FROM owner_candidates WHERE source=?",(key,)).fetchone():
        return True
    if db.execute("SELECT 1 FROM owner_goal_team WHERE source=? LIMIT 1",(key,)).fetchone():
        return True
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='owner_goal_preference'").fetchone()
                and db.execute("SELECT 1 FROM owner_goal_preference WHERE source=? LIMIT 1",(key,)).fetchone())


def withdraw(db,key,when):
    if _has_registry(db):
        db.execute("UPDATE owner_candidates SET withdrawn=? WHERE source=? AND withdrawn IS NULL",(when,key))
    changed=db.execute("UPDATE owner_goal_team SET withdrawn=? WHERE id=? AND withdrawn IS NULL",(when,key))
    check(changed.rowcount==1,_STALE)

def selection(db, kind):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='owner_goal_preference'").fetchone():
        return (0,None)
    row=db.execute("""SELECT p.sequence,p.source,p.chosen,t.withdrawn,r.state,r.accepted
        FROM owner_goal_preference p LEFT JOIN owner_goal_team t ON t.id=p.source
        LEFT JOIN owner_goal_runs r ON r.id=p.source WHERE p.kind=?
        ORDER BY p.sequence DESC LIMIT 1""",(kind,)).fetchone()
    if not row:
        return (0,None)
    seq,key,chosen,withdrawn,state,accepted=row
    # Never fall back to a superseded preference after a withdrawal.
    return (seq,key if chosen and withdrawn is None and state=="accepted" and accepted else None)


def choice_seal(guide, current):
    return digest(["owner-format-choice",guide["source"],guide["kind"],guide["author"],
                   guide["seal"],list(current),"clear" if guide["preferred"] else "prefer"])


def reset_seal(session, kind, current):
    return digest(["owner-format-reset",session,kind,*current])


def reset(db, session, kind, source, seal, at):
    """Remove the exact default even when the old attachment is no longer available."""
    current=selection(db,kind)
    check(current[1] is not None and current[1]==source and reset_seal(session,kind,current)==seal,_STALE)
    db.execute("INSERT INTO owner_goal_preference(kind,source,chosen,at) VALUES(?,?,0,?)",(kind,source,at))


def choose(db, guide, op, seal, at, *, evidence=None):
    """A durable formatting preference, never a grant or an appointment."""
    current=selection(db,guide["kind"])
    check(guide["withdrawn"] is None and op in ("prefer","clear") and
          (op=="clear")==guide["preferred"] and choice_seal(guide,current)==seal,_STALE)
    db.execute("""CREATE TABLE IF NOT EXISTS owner_goal_preference(
        sequence INTEGER PRIMARY KEY, kind TEXT NOT NULL, source TEXT NOT NULL,
        chosen INTEGER NOT NULL CHECK(chosen IN (0,1)), at INTEGER NOT NULL)""")
    db.execute("""CREATE INDEX IF NOT EXISTS owner_goal_preference_kind
                  ON owner_goal_preference(kind,sequence)""")
    if evidence is not None:
        check(op=="prefer" and current[1] is None,_STALE)
        if not any(c[1]=="evidence" for c in db.execute("PRAGMA table_info(owner_goal_preference)")):
            db.execute("ALTER TABLE owner_goal_preference ADD COLUMN evidence TEXT")
        db.execute("INSERT INTO owner_goal_preference(kind,source,chosen,at,evidence) VALUES(?,?,1,?,?)",
                   (guide["kind"],guide["source"],at,evidence))
    else:
        db.execute("INSERT INTO owner_goal_preference(kind,source,chosen,at) VALUES(?,?,?,?)",
                   (guide["kind"],guide["source"],int(op=="prefer"),at))

def draft(record,proof,guide,seal):
    """Rebuild a private handoff to learning_loop.propose, never approve or publish."""
    check(record["state"]=="accepted" and proof.get("ownerVerified") is True
          and guide and guide["source"]==record["id"] and guide["withdrawn"] is None
          and guide.get("seal")==seal and guide["formal"] is False,_STALE)
    step=proof["step"]
    author=_SEATS[step["seat"]]
    check(bot_id(author)==guide["author"] and step["review"]["reviewer"]=="menxia.1"
          and step["action"]==guide["kind"] and step["review"]["decision"]=="approve"
          and step["outputDigest"]==step["review"]["outputDigest"]
          and pattern(step["action"],proof["text"])==guide["text"],_STALE)
    scope={"budget":"核算预算","plan":"制定计划","document":"整理文稿","risk_report":"分析风险"}[guide["kind"]]
    # All strings are fixed or derived from typed digests. Never include the
    # user's text, paths, prompts, bearer values, names, authorization or seals.
    evidence=dict(schema="zhan-owner-method-source/v1",kind=guide["kind"],author=author,
                  sourceOutput=step["outputDigest"],modelReview=step["review"]["evidenceDigest"],
                  delivery=proof["snapshot"],acceptedMs=record["accepted"],formal=False,
                  note="导出时已核对本人签收。此摘要不证明当前仍可借用，不含经验独审签名。")
    filename="source-"+proof["snapshot"]+".json"
    draft=dict(trigger="task_done",author=author,lesson=guide["text"],evidence=[filename],
               target="原承办成员的专业写法，独立复核后另行指定落点",
               fact="一件本人签收的"+scope+"任务符合该格式的提取规则。",
               scope="仅限原成员"+scope+"时的格式参考，服从新任务原话。",
               expiry="撤回、来源不可核对、要求变化或格式不再适用即停止。",
               source="V9 本人签收的本机文字任务，待经验独审")
    return {"candidate.json":draft,filename:evidence}


def candidate(record,proof,guide,seal):
    from base64 import b64encode
    from hashlib import sha256
    from io import BytesIO
    from zipfile import ZipFile, ZipInfo
    documents=draft(record,proof,guide,seal)
    output=BytesIO()
    with ZipFile(output,"w") as archive:
        for name,doc in documents.items():
            archive.writestr(ZipInfo(name),json.dumps(doc,ensure_ascii=False,sort_keys=True,indent=2).encode()+b"\n")
    raw=output.getvalue()
    return dict(schema="zhan-method-handoff/v1",source=proof["snapshot"],formal=False,
                sha256=sha256(raw).hexdigest(),bytes=b64encode(raw).decode("ascii"))
