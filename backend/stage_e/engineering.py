"""Offline, operator-selected roles. Never accept private keys or authors on a V9 route."""
from contextlib import contextmanager
from pathlib import Path
import os
import re
import stat

from batch2_protocol import digest
from verification.review_sources import checksum, directory, parse, read, require
from . import work_order as protocol
from .change_set import compile_changes, patches
from .local_project import _publish
from .revision_edits import revision_edits
from .work_site import Site, apart, command, fresh, materials, write_copy


def _public(key):
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    return key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)


def create(home,role,member,family,*,service=False):
    from . import text_scope
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PrivateFormat, NoEncryption
    require(role in ("engineer","reviewer"))
    require(((member,family)==text_scope.PROGRAMS[role] if service else
             not text_scope.reserved(dict(member=member,family=family))),
            "本机程序身份只能在个人空间按岗位启用。")
    home=fresh(home)
    key=Ed25519PrivateKey.generate()
    pub=_public(key)
    person=dict(member=member,family=family,instance=role+"-"+checksum(pub)[:32], public_key=pub.hex())
    protocol.identity(person)
    home.mkdir(mode=0o700)
    # This directory remains with its operator. Only public.json may be shared.
    private=key.private_bytes(Encoding.Raw,PrivateFormat.Raw,NoEncryption())
    _publish(home/".identity",dict(role=role,secret=private.hex(),identity=digest(person)))
    _publish(home/"public.json",person)
    return person


class Operator:
    def __init__(self,home,role,*,service=False):
        from . import text_scope
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        self.home=directory(home,private=True)
        self.person=parse(read(self.home/"public.json",4096))
        protocol.identity(self.person)
        require(role in text_scope.PROGRAMS and
                (text_scope.program(self.person,role) if service else not text_scope.reserved(self.person)),
                "本机程序身份不接受手工领件或签字。")
        path=self.home/".identity"
        secret=parse(read(path,4096))
        st=path.lstat()
        require(st.st_uid==os.getuid() and not st.st_mode & 0o077 and stat.S_ISREG(st.st_mode),
                "请保护好本人的身份文件和权限。")
        require(secret["role"]==role and role in ("engineer","reviewer"),"该身份不能执行这项操作。")
        self._key=Ed25519PrivateKey.from_private_bytes(bytes.fromhex(secret["secret"]))
        require(self.person["public_key"]==_public(self._key).hex() and secret["identity"]==digest(self.person))
        self.role=role

    def check(self,site):
        apart(self.home,site.data)
        require(getattr(site,self.role)==self.person and not os.path.lexists(self.home/"STOP"),
                "当前委托与独立身份不符，或身份已停用。")
        site.current()

    def authorize(self,site,raw):
        self.check(site)
        if site.accepted:
            # A completed order can only yield a separately authorized co-change statement.
            req=parse(raw)
            require(self.role=="reviewer" and req["protocol"]==protocol.REUSE
                    and req["action"] in ("confirm","reject") and req["goal"]==site.goal
                    and req["project"]==site.ref and req["reviewer"]==self.person
                    and protocol.encoded(req)==raw)
            from verification.review_links import check
            check(site,dict(req,action="confirm"))
        signature=self._key.sign(raw)
        self._key.public_key().verify(signature,raw)
        return signature

    def attest(self,site,record,saved,published):
        """The caller holds the exclusive goal lock. A replay verifies but never re-signs."""
        self.check(site)
        raw=protocol.encoded(record)
        if os.path.lexists(saved):
            original=read(saved,len(raw)+256)
            signed=parse(original)
            require(type(signed) is dict and set(signed)=={"record","signature"}
                    and protocol.encoded(signed)==original and protocol.encoded(signed["record"])==raw,
                    "本版已有不同的签署记录。")
            protocol.verify(self.person,record,signed["signature"])
            return signed
        require(not os.path.lexists(published),"已发出回件但缺少本人的签署原件，请先核对。")
        return dict(record=record,signature=self.authorize(site,raw).hex())


def settings(data,source,engineer,reviewer,limit):
    """First use pins a private copy and two public identities. Reopen never expands a grant."""
    if source is None:
        require(engineer is reviewer is limit is None,"重开时只需提供原来的数据目录。")
        directory(data,private=True)
        conf=parse(read(data/"project.json",16384))
        require(set(conf)=={"mode","engineer","reviewer","orders","sources"} and conf["mode"]==protocol.ENGINE)
        policy=protocol.configuration(conf["engineer"],conf["reviewer"],conf["orders"])
        for name in ("engineer","reviewer"):
            require(parse(read(data/(name+".json"),4096))==conf[name])
        files=materials(data/"samples",sealed=True)
        require(conf["sources"]==digest({k:checksum(v) for k,v in files.items()}),"项目原件已改变。")
        work=data/"work"
        if (work/"authority.json").exists():
            grant=parse(read(work/"authority.json",16384))
            require(grant["development"]["policy"]==policy and grant["reviewer"]==conf["reviewer"]
                    and grant["rehearsal"] is False,"原委托和重开参数不一致。")
        return conf
    require(engineer is not None and reviewer is not None,"首次打开项目需要工程作者和独审员各自提供的公开身份。")
    data=fresh(data)
    apart(data,source)
    for path in (engineer,reviewer):
        apart(path,source)
        apart(path,data)
    who,review=parse(read(engineer,4096)),parse(read(reviewer,4096))
    limit=1 if limit is None else limit
    protocol.configuration(who,review,limit)
    files=materials(source)
    conf=dict(mode=protocol.ENGINE,engineer=who,reviewer=review,orders=limit,
              sources=digest({k:checksum(v) for k,v in files.items()}))
    data.mkdir(mode=0o700)
    write_copy(data/"samples",files)
    _publish(data/"engineer.json",who)
    _publish(data/"reviewer.json",review)
    _publish(data/"project.json",conf)
    return conf


def _pending(site):
    number=site.latest()
    order=site.ticket(number)
    require(not any(os.path.lexists(site.folder/name) for name in
            ("approved-plan.json","meta.json",f"trial-{number}.json",f"proposal-{number}.json")),
            "这版已进入审核，请查看最新任务。")
    return order


def checkout(data,goal,operator,destination):
    return _deliver_copy(data,goal,operator,destination,include_guidance=False)[0]


def checkout_with_guidance(data,goal,operator,destination):
    """The CLI should never fail a second lock acquisition after creating a writable copy."""
    return _deliver_copy(data,goal,operator,destination,include_guidance=True)


def _deliver_copy(data,goal,operator,destination,*,include_guidance):
    require(operator.role=="engineer")
    apart(destination,data)
    apart(destination,operator.home)
    with command(data,goal,wait=1.5):
        site=Site(data,goal)
        operator.check(site)
        order=_pending(site)
        files=materials(site.source,order["sources"],sealed=True)
        if "afterReturn" in order:
            files.update(site.returned_files())
        groups=_groups(site) if include_guidance else []
        operator.check(site)
        write_copy(destination,files)
        _publish(operator.home/(digest(order)+".order"),order)
    return order,groups


def _links(site,revision):
    """Use the original order lock. An intervening stop or a new grant changes the revision."""
    from .decision_costs import _reader
    from verification.review_links import check
    dbpath=site.work/"goals/.requests.sqlite3"
    with _reader(dbpath) as db:
        goal,ref=db.execute("SELECT goal,request FROM development_reuse WHERE revision=? AND enabled=1",
                            (revision,)).fetchone()
    require(goal!=site.goal and re.fullmatch("[a-f0-9]{64}",ref))
    with command(site.data,goal,wait=.5):
        old=Site(site.data,goal,accepted=True)
        require(old.ref==site.ref and old.sources==site.sources and old.scope==site.scope
                and old.mandate["team"]==site.mandate["team"])
        with _reader(dbpath) as db:
            require(db.execute("""SELECT revision,request,enabled FROM development_reuse
                WHERE goal=? ORDER BY rowid DESC LIMIT 1""",(goal,)).fetchone()==(revision,ref,1))
        raw=read(old.private/"reuse-requests"/(ref+".json"),65536)
        require(checksum(raw)==ref)
        return check(old,parse(raw),confirmed=True)


def _groups(site):
    import sqlite3
    from batch2_protocol import Refusal
    groups=[]
    for revision in protocol.file_comparisons(site.mandate):
        try:
            paths=_links(site,revision)
        except (OSError,ValueError,TypeError,KeyError,Refusal,sqlite3.Error,RuntimeError):
            # Optional advice cannot reopen a past order or block the new job.
            continue
        if paths not in groups:
            groups.append(paths)
    return groups


def guidance(data,goal,operator):
    """Optional same-snapshot checklists. Never return a prior goal, decision text or author."""
    require(operator.role=="engineer")
    with command(data,goal):
        site=Site(data,goal)
        operator.check(site)
        ticket=_pending(site)
        require(read(operator.home/(digest(ticket)+".order"),protocol.LIMIT)==protocol.encoded(ticket))
        groups=_groups(site)
        operator.check(site)
        return groups


def submit(data,goal,operator,expected,revision,notes):
    require(operator.role=="engineer" and re.fullmatch("[a-f0-9]{64}",expected))
    protocol.validate_notes(notes)
    apart(revision,data)
    apart(revision,operator.home)
    with command(data,goal,exclusive=True,wait=1.5):
        site=Site(data,goal)
        operator.check(site)
        order=_pending(site)
        require(digest(order)==expected and read(operator.home/(expected+".order"))==protocol.encoded(order),
                "不是领取时的版本，请核对最新退回说明。")
        inventory=site.base["inventory"]
        edits=revision_edits(site.source,inventory,revision)
        jobs=compile_changes(site.source,inventory,edits,limit=site.config["files"])
        patch=patches(site.source,inventory,jobs)["forward"]
        record=protocol.statement(order,notes,digest(edits),
            {j["output"]:j["expected_sha256"] for j in jobs},patch)
        saved=operator.home/(expected+".submission")
        published=directory(site.private/"engineering-requests",private=True)/(expected+".candidate")
        signed=operator.attest(site,record,saved,published)
        item=dict(round=order["round"],mandate=order["mandate"],result=dict(**notes,edits=edits),signature=signed["signature"])
        require(len(protocol.encoded(item))<=protocol.LIMIT and
                len(patch.encode())<protocol.LIMIT-128*1024,"修改内容超过工单上限。")
        _publish(saved,signed)
        require(_pending(site)==order)
        operator.check(site)
        _publish(published,item)
    return record


@contextmanager
def live(data,goal,operator,*,exclusive=False,wait=0):
    with command(data,goal,exclusive=exclusive,wait=wait):
        site=Site(data,goal)
        operator.check(site)
        yield site
