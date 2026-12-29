"""Installed, local Chromium handoff test. Disposable fixtures, receipt only. No code execution in samples."""
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from urllib.parse import urlsplit
from zipfile import ZipFile
import argparse
import json
import os
import pty
import re
import select
import signal
import stat
import subprocess
import sys
import traceback

PUBLIC = Path(__file__).resolve().parent.parent
ROOT = PUBLIC.parent
F = json.loads((PUBLIC / 'fixture.json').read_bytes())
API = '/api/stage-e/'
SHELF = API + 'project-shelf/'
ROLES = ('engineer', 'reviewer')
WISH, NAME = F['wish'], F['title']
SEND = '新建、交办并接收回件'
ORIGINAL = '打开原单'
FOLLOW = SHELF + 'follow-ups'
REC = re.compile('已接件|已收件|已领件|已领取|已收到|已接收试件|已签领|收件完成')
TEST = re.compile('实测|实际测试|实际核验|实际验证|等待测试|等待独审方测试|待测试')
UNSAFE = re.compile(r'(?i)#launch=|https?://|/workspace/|/tmp/|PRIVATE KEY|\b(?:token|secret|cookie)\b')


def digest(b):
    return sha256(b).hexdigest()


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds')


def fresh_env(folder):
    return dict(HOME=str(folder), TMPDIR=str(folder), LANG='C.UTF-8', PATH=os.defpath)


def bytes_map(texts):
    return {name: text.encode() for name, text in texts.items()}


def checksums(data):
    return {name: digest(content) for name, content in data.items()}


def tree(root):
    assert root.is_dir() and not root.is_symlink()
    items = list(root.rglob('*'))
    assert all(not x.is_symlink() for x in items)
    return {f.relative_to(root).as_posix(): f.read_bytes() for f in items if f.is_file()}


def exact(root, expected):
    actual = tree(root)
    assert actual == bytes_map(expected)
    return checksums(actual)


def masked(text):
    assert not UNSAFE.search(text)
    return re.sub(r'[A-Za-z0-9_=-]{43,}', '[摘要或公钥已略]', text)


def explicit(text):
    return bool(REC.search(text) and TEST.search(text))


def installed(archive, sha, base, extract):
    assert digest(archive.read_bytes()) == sha
    checked = set()
    with ZipFile(archive) as bundle:
        for member in bundle.infolist():
            item = base / member.filename
            assert item.resolve().is_relative_to(base) and not stat.S_ISLNK(member.external_attr >> 16)
            if member.is_dir():
                if extract:
                    item.mkdir(parents=True, exist_ok=True)
                continue
            assert item not in checked and not item.is_symlink()
            blob = bundle.read(member)
            if extract:
                item.parent.mkdir(parents=True, exist_ok=True)
                with item.open('xb') as fh:
                    fh.write(blob)
                item.chmod(0o700 if (member.external_attr >> 16) & 0o111 else 0o600)
            assert item.read_bytes() == blob
            checked.add(item)
    assert checked == {p for p in base.rglob('*') if p.is_file()}
    app = base / 'zhan-project/start.py'
    assert app in checked and os.access(app, os.X_OK)
    return app, len(checked)


def has_received(value):
    if isinstance(value, dict):
        return value.get('reviewReceived') is True or any(has_received(v) for v in value.values())
    if isinstance(value, list):
        return any(has_received(v) for v in value)
    return value == 'reviewReceived'


@contextmanager
def application(app, home, rec):
    """Start normally with the private terminal. Never store the one-time URL."""
    master, slave = pty.openpty()
    env = fresh_env(home)
    proc = subprocess.Popen([app], stdin=subprocess.DEVNULL, cwd=home, env=env, stdout=slave, stderr=subprocess.PIPE)
    os.close(slave)
    try:
        end = monotonic() + 165
        buf = b''
        while monotonic() < end:
            if not select.select([master], [], [], max(.1, end - monotonic()))[0]:
                break
            chunk = os.read(master, 4096)
            if not chunk:
                break
            lines = (buf + chunk).split(b'\n')
            buf = lines.pop()
            for line in lines:
                assert b'owner JSON' not in line
                if line.startswith(b'http://127.0.0.1:'):
                    assert re.fullmatch(rb'http://127\.0\.0\.1:\d+/stage-e-genui\.html#launch=[A-Za-z0-9_-]{43}', line.strip())
                    rec['ready'] = stamp()
                    yield line.decode().strip()
                    return
        raise TimeoutError('start')
    finally:
        os.close(master)
        if proc.poll() is None:
            proc.send_signal(signal.SIGINT)
        try:
            proc.communicate(timeout=70)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            raise
        rec.update(exit=proc.returncode, stopped=stamp())


class Run:
    def __init__(self, args, base, r, out):
        self.args, self.base, self.r, self.out = args, base, r, out
        self.mobile = args.width == 390
        self.height = 844 if self.mobile else 900
        self.mode = F['widthModes'][str(args.width)]
        self.home = base / 'h'
        self.home.mkdir()
        self.env = fresh_env(self.home)
        self.data = self.home / '.local/share/zhan'
        self.inbox = self.home / 'inbox'
        self.p = self.waiter = None
        self.current_phase = 'setup'
        self.started = monotonic()
        self.required = []
        self.switch = False
        self.r.update(start=stamp(), mode=self.mode, width=args.width, height=self.height,
            touch=self.mobile, sessions=[], actions=[], events=[], posts=[], failures=[], commands=[],
            flags=[], screens=[], observations=[], issues=[], live=[], orders=[], sampleExecuted=False,
            ownerAccepted=False, reviewDecisionIssued=False, fixture=True)
        self.app, r['packageFiles'] = installed(args.zip, args.sha256, base / 'kit', True)
        self.r['manifestSha256'] = digest((self.app.parent / 'manifest.json').read_bytes())
        self.last_mark = None

    def ms(self):
        return round(1000 * (monotonic() - self.started))

    def emit(self, name, **extra):
        self.r['events'].append(dict(ms=self.ms(), event=name, **extra))
        print(self.args.run, name, extra, flush=True)

    def watch(self, text, origin):
        ok = explicit(text)
        self.r['observations'].append(dict(where=origin, explicit=ok, text=masked(text).splitlines(), ms=self.ms()))
        if not ok:
            self.r['issues'].append(origin)
            print('No explicit receipt', origin, flush=True)
        return ok

    def command(self, op, *argv):
        assert op in {'check', 'identity', 'checkout', 'submit', 'receive-reviews', 'orders'}
        entry = dict(command=op, ms=self.ms())
        self.r['commands'].append(entry)
        child = subprocess.Popen([sys.executable, '-IB', self.app, op, *map(str, argv)], cwd=self.home, env=self.env,
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        return child, entry

    def read(self, handle, seconds=240):
        child, entry = handle
        end = monotonic() + seconds
        try:
            while True:
                assert monotonic() < end
                try:
                    out, err = child.communicate(timeout=.18 if self.p is not None else seconds)
                    break
                except subprocess.TimeoutExpired:
                    if self.p is not None:
                        self.p.wait_for_timeout(130)
                        assert not self.r['failures']
            entry.update(exit=child.returncode, finishedMs=self.ms())
            if child.returncode:
                entry['message'] = re.sub(r'[A-Za-z0-9_/-]{16,}', '…', re.sub(
                    r'(?:https?://|/|#launch=)\S+', '…', err.decode(errors='replace').splitlines()[-1] if err else ''))[:150]
                raise RuntimeError(op)
            return json.loads(out)
        finally:
            if child.poll() is None:
                child.kill()
                child.communicate()

    def cli(self, op, *argv):
        return self.read(self.command(op, *argv))

    def setup(self):
        check = self.cli('check')
        assert check['revision'] == self.args.revision
        self.r['checkedRevision'] = check['revision']
        self.ident = {}
        for root in ('source', 'independent'):
            for name, text in F['files'].items():
                target = self.home / root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(text.encode())
            assert exact(self.home / root, F['files']) == F['sourceSha256']
        assert all(not (self.home / 'source' / n).samefile(self.home / 'independent' / n) for n in F['files'])
        assert checksums(bytes_map(F['expected'])) == F['expectedSha256']
        for role in ROLES:
            role_dir = self.home / role
            identity = self.cli('identity', '--role', role, '--member', 'fixture-' + role,
                                '--family', 'test-' + role, '--home', role_dir)
            pub = role_dir / 'public.json'
            assert Path(identity['public']).resolve() == pub
            person = json.loads(pub.read_bytes())
            assert person['member'] == 'fixture-' + role and person['family'] == 'test-' + role
            self.ident[role] = person
        assert self.ident['reviewer']['public_key'] != self.ident['engineer']['public_key']
        self.r['roleKeyDigests'] = {role: digest(self.ident[role]['public_key'].encode()) for role in ROLES}
        self.inbox.mkdir(mode=0o700)
        assert stat.S_IMODE(self.inbox.stat().st_mode) == 0o700 and not list(self.inbox.iterdir())
        assert not self.data.exists()
        self.emit('fresh-fixtures')

    def guard(self, route):
        req, u = route.request, urlsplit(route.request.url)
        op = u.path.rsplit('/', 1)[-1]
        local = (u.scheme == 'http' and u.hostname == '127.0.0.1' and u.port
                 and u.netloc == '127.0.0.1:' + str(u.port) and not u.fragment)
        if local and self.switch and req.method == 'GET' and req.is_navigation_request() and (
                u.path == '/stage-e-genui.html' and not u.query and u.netloc != self.origin):
            self.origin = u.netloc
            self.switch = False
        if local and u.netloc == self.origin:
            if req.method in ('GET','HEAD'):
                return route.continue_()
            if req.method == 'POST' and not u.query and self.required and op == self.required[0] and (
                    (op in ('launch','deliberations') and u.path == API + op)
                    or (op in ('projects','prepare','create','reopen') and u.path.startswith(SHELF))):
                self.required.pop(0)
                return route.continue_()
        safe = op if re.fullmatch('[a-z-]{1,28}',op) else 'unknown'
        self.r['failures'].append([req.method, safe, bool(local)])
        print('Blocked', req.method, safe, flush=True)
        return route.abort()

    def response(self, response):
        if response.request.method == 'POST':
            name = urlsplit(response.url).path.rsplit('/',1)[-1]
            self.r['posts'].append(dict(op=name, status=response.status, ms=self.ms(), phase=self.current_phase))
            if not response.ok:
                self.r['failures'].append([name, response.status])

    def progress(self, req):
        if req.method == 'GET' and urlsplit(req.url).path == FOLLOW:
            try:
                resp = req.response()
                if resp and resp.ok:
                    data = resp.json()
                    hits = [item for item in data.get('items',[]) if item.get('title') == NAME]
                    status = any(has_received(x) for x in hits)
                    observed = (len(hits),status)
                    if observed != self.last_mark:
                        self.r['flags'].append(dict(ms=self.ms(), entries=len(hits), reviewReceived=status,
                                                    session=len(self.r['sessions'])))
                        self.last_mark = observed
            except Exception:
                self.r['unavailableResponses'] = self.r.get('unavailableResponses',0) + 1

    @contextmanager
    def session(self, browser):
        rec = {}
        self.r['sessions'].append(rec)
        self.last_mark = None
        self.current_phase = 'setup' if len(self.r['sessions'])==1 else 'restart'
        with application(self.app,self.home,rec) as url:
            self.origin = urlsplit(url).netloc
            self.switch, self.required = False, ['launch']
            context = browser.new_context(viewport={'width':self.args.width, 'height':self.height},
                  is_mobile=self.mobile, has_touch=self.mobile, service_workers='block', timezone_id='Asia/Shanghai')
            context.route('**/*',self.guard)
            context.route_web_socket('**/*', lambda ws: (self.r['failures'].append('socket'),ws.close()))
            p = self.p = context.new_page()
            p.set_default_timeout(90000)
            p.on('pageerror', lambda e: self.r['failures'].append('page-error'))
            p.on('dialog', lambda d: (self.r['failures'].append('dialog'), d.dismiss()))
            p.on('response',self.response)
            p.on('requestfinished',self.progress)
            try:
                p.goto(url,wait_until='commit')
                self.btn('工程项目').wait_for(state='visible',timeout=125000)
                assert not self.required and not urlsplit(p.url).fragment
                self.live('personal')
                yield
                assert not self.required and not self.switch and not self.r['failures']
            except Exception:
                try: self.shot('interrupted')
                except Exception: pass
                raise
            finally:
                context.close()
                self.p = None
        assert rec['exit'] == 0

    def live(self, where):
        # Read the public switch, with no dispatch request.
        value = self.p.evaluate('async()=> (await (await fetch("/api/stage-e/integration")).json()).liveDispatch')
        assert value is False
        self.r['live'].append(dict(where=where, value=value, ms=self.ms()))

    def btn(self, label, scope=None):
        return (scope if scope is not None else self.p).get_by_role('button', name=label, exact=True).first

    def record(self, label, kind):
        self.r['actions'].append(dict(ms=self.ms(), phase=self.current_phase, label=label, kind=kind))
        print(self.args.run, self.current_phase, label, flush=True)

    def press(self, label, *, control=None, posts=(), grant=False):
        assert not self.required and not self.switch
        assert label not in ('签收本次交付', '通过', '退回修改', '暂停派工')
        self.required = list(posts)
        self.switch = bool(posts and posts[-1] == 'launch')
        target = control if control is not None else self.btn(label)
        target.wait_for(state='visible',timeout=160000)
        if self.mobile:
            target.tap(timeout=120000)
        else:
            target.click(timeout=120000)
        self.record(label,'grant' if grant else 'button')

    def shot(self, name):
        p = self.p
        assert not p.is_closed() and not urlsplit(p.url).fragment
        body = p.locator('body').inner_text(timeout=12000)
        display = masked(body).splitlines()
        assert not any(x in body for x in [str(self.home),str(self.app), '#launch='])
        overflow = p.evaluate('document.documentElement.scrollWidth - innerWidth')
        entry = dict(ms=self.ms(),name=name, text=display, overflow=overflow)
        p.screenshot(path=self.out / (name+'.png'), animations='disabled',timeout=60000)
        self.r['screens'].append(entry)
        assert overflow <= 1 and not self.r['failures']

    def card(self):
        return self.p.locator('.wish-row').filter(has_text=WISH)

    def projects(self):
        paths = list(self.data.glob('zhan-projects-*/*/project'))
        assert all(p.is_dir() and p.resolve().is_relative_to(self.home) and not p.is_symlink() for p in paths)
        return paths

    def orders(self, phase):
        response = self.cli('orders','--data',self.project)
        assert response['limit'] == F['limit']
        row, = response['goals']
        goal = row['goal']
        assert re.fullmatch('g-[a-f0-9]{10}',goal)
        if hasattr(self,'goal'):
            assert self.goal == goal
        self.goal = goal
        stage = masked(row['stage'])
        self.r['orders'].append(dict(ms=self.ms(),phase=phase,goal=goal,limit=response['limit'],count=1,stage=stage))
        if phase=='issued':
            assert '作者' in stage and '第 1 轮' in stage
        else:
            if not (explicit(stage) and '第 1 轮' in stage):
                print('Unexpected CLI state',stage,flush=True)
                self.r['issues'].append('cli-' + phase)
            assert not re.search('已交付|已通过|已签收|完成交付', stage)
        self.emit('orders',phase=phase,goal=goal,state=stage)

    def dispatch(self):
        p = self.p
        assert not self.projects() and self.card().count()==0
        self.shot('00-empty')
        self.current_phase='save'
        self.press('说说我的想法')
        editor=p.locator('textarea:visible')
        editor.fill(WISH)
        self.record('原话','field')
        self.press('仅讨论',posts=['deliberations'])
        expect(p.locator('.discussion')).to_contain_text(WISH,timeout=120000)
        self.btn('交给受托工程').wait_for(state='visible')
        assert not self.projects()
        self.shot('01-saved')
        self.current_phase='dispatch'
        self.press('交给受托工程',posts=['projects'])
        self.btn('新建工程').wait_for(state='visible')
        self.press('新建工程')
        for label,value in [('项目名称',NAME),('工单上限',str(F['limit']))]:
            control=p.get_by_label(label,exact=True)
            control.fill(value)
            self.record(label,'field')
            expect(control).to_have_value(value)
        for label,path in [('选择源码目录','source'),('工程作者公开身份','engineer/public.json'),
                           ('独审员公开身份','reviewer/public.json')]:
            p.get_by_label(label,exact=True).set_input_files(self.home/path)
            self.record(label,'choice')
        self.press('核对授权范围',posts=['prepare'])
        self.btn(SEND).wait_for(state='visible',timeout=200000)
        self.btn('授权新建并交办').wait_for(state='visible')
        dialog=p.get_by_role('dialog').last
        actual=dialog.inner_text()
        fields=[WISH, NAME, *F['files']]
        fields.extend(self.ident[role][key] for role in ROLES for key in ('member','public_key'))
        self.shot('02-scope')
        assert all(s in actual for s in fields)
        assert all(re.search(pattern,actual) for pattern in (
            r'上限\s*4\s*张', r'剩余\s*3\s*张',r'已有\s*0\s*张',r'最多共\s*1\s*张','不含以后新开的单','签收'))
        checks=dialog.evaluate("""el=>({
            selected:el.querySelectorAll('input:checked,[aria-pressed=true],[aria-checked=true],[aria-selected=true]').length,
            overflow:[...el.querySelectorAll('button,p,li')].filter(e=>e.clientWidth>10 && e.scrollWidth>e.clientWidth+2).map(e=>e.tagName),
            autoAction:el.contains(document.activeElement)&&document.activeElement.matches('button')?document.activeElement.innerText:null,
            buttons:[...el.querySelectorAll('button')].map(e=>[e.innerText,e.disabled,Math.round(e.getBoundingClientRect().height)])})""")
        assert not checks['selected'] and checks['autoAction'] not in (SEND,'授权新建并交办')
        self.r['scope']=dict(identitiesAndFiles=True, limit=4, remaining=3, initialBatch=0, maxBatch=1, checks=checks)
        if checks['overflow']:
            self.r['issues'].append('preview-overflow')
        self.btn(SEND).scroll_into_view_if_needed()
        self.shot('03-receive-choice')
        assert not self.projects()
        self.press(SEND,posts=['create','launch'],grant=True)
        self.r['authorizedMs']=self.ms()
        self.r['authorizedAtAction']=len(self.r['actions'])
        self.current_phase='handoff'
        expect(self.card()).to_have_count(1,timeout=240000)
        expect(self.card()).to_contain_text(NAME,timeout=135000)
        expect(self.card()).to_contain_text('工程作者',timeout=120000)
        self.shot('04-waiting-author')
        assert not self.switch and not self.required and not explicit(self.card().inner_text())
        self.project, = self.projects()
        self.orders('issued')
        self.stage=self.project/'work/goals'/self.goal
        target=self.stage/'order-1.json'
        until=monotonic()+150
        while not target.is_file() and monotonic()<until:
            p.wait_for_timeout(350)
        self.r.update(orderSha256=digest(target.read_bytes()),goal=self.goal)
        assert not any(self.stage.glob('trial-*.json'))
        assert exact(self.project/'samples',F['files'])==F['sourceSha256']
        self.emit('issued',goal=self.goal)

    def receive_args(self, wait):
        scope=['--goal',self.goal] if self.mode=='goal' else ['--current']
        return ('--data', self.project, '--home', self.home/'reviewer', '--originals', self.home/'independent',
                '--inbox',self.inbox,*scope,'--wait',str(wait))

    def ensure_waiting(self):
        child=self.waiter[0]
        if child.poll() is not None:
            data=self.read(self.waiter,10)
            self.r['earlyReturn']=[o.get('status') for o in data.get('orders',[]) if o.get('status') in
                ('waiting','attention','skipped','received','existing')]
            raise AssertionError('receiver exited before author')
        assert not list(self.inbox.iterdir()) and not any(self.stage.glob('trial-*.json'))

    def author(self):
        copy=self.home/'revision'
        base=('--data',self.project,'--goal',self.goal,'--home',self.home/'engineer')
        o=self.cli('checkout',*base,'--destination',copy)
        assert o['original']==WISH and o['round']==1 and o['previous'] is None
        self.r['checkedOut']=exact(copy,F['files'])
        assert not (copy/'src/title.ts').samefile(self.home/'source/src/title.ts')
        (copy/'src/title.ts').write_bytes(F['expected']['src/title.ts'].encode())
        self.r['submitted']=exact(copy,F['expected'])
        self.ensure_waiting()
        self.r['receiverAliveBeforeSubmit']=True
        self.emit('author-ready',receiverWaiting=True)
        self.r['submitStartMs']=self.ms()
        inputs=F['inputs']
        self.cli('submit',*base,'--order',o['order'],'--revision',copy,'--summary',inputs['summary'],
                 '--why',inputs['why'],'--accept',inputs['accept'])
        self.r['submittedMs']=self.ms()
        self.emit('author-submitted')

    def result(self, obj, expected):
        received,=obj['orders']
        assert received['goal']==self.goal and received['round']==F['round']
        assert re.fullmatch('[a-z-]{1,32}',received['status'])
        self.emit('receive-reviews',status=received['status'])
        assert received['status']==expected
        trial=received['trial']
        assert isinstance(trial,str) and trial not in ('.','..') and re.fullmatch('[A-Za-z0-9_.:-]{1,220}',trial)
        location=self.inbox/trial
        assert location.resolve().parent==self.inbox and not location.is_symlink()
        summary=dict(goal=self.goal,round=received['round'],status=expected,ms=self.ms(),
                     trialIdSha256=digest(trial.encode()),files=exact(location,F['expected']))
        if expected=='received':
            self.target=location
            self.trial=trial
            self.first_copy=[(location/n).stat().st_ino for n in sorted(F['files'])]
            self.r['receipt']=summary
            self.r['arrivalActions']=len(self.r['actions'])-self.r['authorizedAtAction']
            assert self.r['arrivalActions']==0
        else:
            assert trial==self.trial and location==self.target
            self.r['sameFilesOnRecheck']=self.first_copy==[(location/n).stat().st_ino for n in sorted(F['files'])]
            self.r['existingReceipt']=summary
        assert all(not (location/n).samefile(self.home/'independent'/n) for n in F['files'])
        assert all(not (location/n).samefile(self.home/'revision'/n) for n in F['files'])
        assert not any(p for p in self.inbox.iterdir() if p.is_dir() and p!=location and
                       ((p/'src/title.ts').exists() or (p/'README.md').exists()))
        self.emit('inbox-bytes',changed=1,unmodified=1)

    def handoff(self):
        assert self.waiter is None and not list(self.inbox.iterdir())
        self.r['receiverStartedMs']=self.ms()
        self.waiter=self.command('receive-reviews',*self.receive_args(600))
        self.emit('receiver-waiting',mode=self.mode)
        try:
            self.p.wait_for_timeout(900)
            self.ensure_waiting()
            self.author()
            obj=self.read(self.waiter,710)
            self.r['receivedMs']=self.ms()
            self.result(obj,'received')
        finally:
            child=self.waiter[0]
            if child.poll() is None:
                child.terminate()
                try:
                    child.communicate(timeout=20)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.communicate()
            self.waiter=None
        self.current_phase='observe'
        self.r['trialSha256']=digest((self.stage/'trial-1.json').read_bytes())
        self.check_integrity('first-arrival')

    def check_integrity(self, phase):
        assert self.projects()==[self.project]
        assert [x for x in (self.project/'work/goals').glob('g-*') if x.is_dir()]==[self.stage]
        assert list(self.stage.glob('order-*.json'))==[self.stage/'order-1.json']
        assert list(self.stage.glob('trial-*.json'))==[self.stage/'trial-1.json']
        assert digest((self.stage/'order-1.json').read_bytes())==self.r['orderSha256']
        assert digest((self.stage/'trial-1.json').read_bytes())==self.r['trialSha256']
        for pattern in ('acceptance.json','decision-*.json','approved-plan.json'):
            assert not any(self.stage.glob(pattern))
        for source in (self.home/'source',self.home/'independent',self.project/'samples'):
            assert exact(source,F['files'])==F['sourceSha256']
        assert exact(self.target,F['expected'])==F['expectedSha256']
        assert exact(self.home/'revision',F['expected'])==F['expectedSha256']
        self.r.setdefault('integrity',[]).append(dict(phase=phase,ms=self.ms(),orders=1,trials=1,
                    decisions=0,accepted=False,originals=F['sourceSha256'],inbox=F['expectedSha256']))
        self.emit('integrity',phase=phase)

    def see_card(self, cold=False):
        card=self.card()
        expect(card).to_have_count(1,timeout=125000)
        expect(card).to_contain_text(NAME,timeout=90000)
        end=monotonic()+90
        while monotonic()<end and not explicit(card.inner_text()):
            self.p.wait_for_timeout(750)
        field='cold' if cold else 'initial'
        direct=explicit(card.inner_text())
        self.r[field+'CardAuto']=direct
        if not direct:
            self.shot(('11' if cold else '05')+'-before-reload')
            self.p.reload(wait_until='commit',timeout=80000)
            self.record('重载个人页','reload')
            expect(card).to_contain_text(NAME,timeout=105000)
            end=monotonic()+55
            while monotonic()<end and not explicit(card.inner_text()):
                self.p.wait_for_timeout(700)
        self.watch(card.inner_text(),field+'-card')
        self.shot('11-restarted' if cold else '05-received')
        self.live(field+'-after-receipt')
        self.emit('personal-check',direct=direct,explicit=explicit(card.inner_text()))
        assert '已交付' not in card.inner_text() and '可签收' not in card.inner_text()

    def open_original(self,cold=False):
        p=self.p
        prefix='cold' if cold else 'initial'
        self.current_phase=prefix+'-lookup'
        card=self.card()
        if card.get_attribute('aria-expanded')=='false':
            self.press('展开目标原话',control=card)
        self.press('查看讨论')
        self.btn('核对原工程').wait_for(state='visible',timeout=120000)
        discussion=p.locator('.discussion')
        expect(discussion).to_contain_text(WISH)
        expect(discussion).to_contain_text(NAME)
        self.watch(discussion.inner_text(),prefix+'-idea')
        self.shot('12-restarted-idea' if cold else '06-idea')
        self.press('核对原工程')
        self.btn(ORIGINAL).wait_for(state='visible',timeout=160000)
        panel=p.get_by_role('dialog').last
        text=panel.inner_text()
        assert NAME in text and re.search(r'上限\s*4\s*张，剩余\s*3\s*张',text)
        assert all(x in text for x in F['files'])
        assert all(self.ident[role]['public_key'] in text for role in ROLES)
        self.btn(ORIGINAL).scroll_into_view_if_needed()
        self.shot('13-restarted-scope' if cold else '07-original-scope')
        previous=self.origin
        with p.expect_response(lambda r:r.ok and urlsplit(r.url).path==API+'workspaces'
                               and urlsplit(r.url).netloc!=previous,timeout=235000) as listing:
            self.press(ORIGINAL,posts=['reopen','launch'])
        desk=listing.value.json()
        assert self.origin!=previous and desk['projectShelf']['focusGoal']==self.goal
        assert desk['development']['calls']==0
        self.r.setdefault('desks',[]).append(dict(goal=self.goal,modelCalls=0,remaining=3,ms=self.ms()))
        task=p.get_by_role('dialog', name='详情',exact=True)
        expect(task).to_contain_text(WISH,timeout=120000)
        expect(task).to_contain_text('任务详情',timeout=90000)
        self.shot('14-restarted-detail' if cold else '08-original-detail')
        text=task.inner_text()
        assert not self.btn('签收本次交付',task).is_visible()
        assert not self.btn('下载完整试用副本',task).is_visible()
        assert not re.search('核验已通过|独审已通过|已完成交付',text)
        if not explicit(text):
            group=task.get_by_text('分工与施工记录',exact=True).first
            if group.is_visible():
                self.press('分工与施工记录',control=group)
                self.shot('15-restarted-record' if cold else '09-original-record')
                text=task.inner_text()
        self.watch(text,prefix+'-detail')
        self.live(prefix+'-project')
        self.orders(prefix+'-project')
        self.check_integrity(prefix+'-project')

    def scenario(self,browser):
        with self.session(browser):
            self.dispatch()
            self.handoff()
            self.see_card()
            self.orders('before-lookup')
            self.open_original()
        assert not browser.contexts
        self.check_integrity('after-stop')
        with self.session(browser):
            self.see_card(cold=True)
            self.open_original(cold=True)
        assert not browser.contexts
        self.current_phase='recheck'
        self.result(self.cli('receive-reviews',*self.receive_args(0)),'existing')
        self.orders('after-restart')
        self.check_integrity('final')
        assert not self.r['failures'] and not self.required and not self.switch
        self.r['progressSignalSeen']=any(x['reviewReceived'] for x in self.r['flags'])
        if not self.r['progressSignalSeen']:
            self.r['issues'].append('no-reviewReceived-in-observed-progress')
        self.emit('finished',issues=self.r['issues'])

    def counts(self):
        totals={}
        for key in dict.fromkeys(a['phase'] for a in self.r['actions']):
            entries=[a['kind'] for a in self.r['actions'] if a['phase']==key]
            totals[key] = dict(buttons=entries.count('button')+entries.count('grant'),
                              grants=entries.count('grant'),choices=entries.count('choice'),
                              fields=entries.count('field'),reloads=entries.count('reload'))
        self.r['counts']=totals
        self.r['buttonsFromHome']=sum(totals.get(k,{}).get('buttons',0) for k in ('save','dispatch'))
        self.r['buttonsFromSavedIdea']=totals.get('dispatch',{}).get('buttons',0)

    def run(self):
        self.setup()
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path='/usr/bin/chromium',env=self.env,args=[
                    '--disable-background-networking','--no-first-run','--disable-sync','--no-proxy-server',
                    '--disable-component-update','--disable-domain-reliability',
                    '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1'])
            self.r['browser']=browser.version
            try:
                self.scenario(browser)
            finally:
                browser.close()
                self.counts()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--zip',type=Path,required=True)
    parser.add_argument('--sha256',required=True)
    parser.add_argument('--revision',required=True)
    parser.add_argument('--width',type=int,choices=(390,1280),required=True)
    parser.add_argument('--run',required=True)
    args=parser.parse_args()
    os.umask(0o077)
    assert not sys.flags.optimize and sys.flags.dont_write_bytecode
    args.zip=args.zip.resolve(strict=True)
    assert re.fullmatch('[a-f0-9]{40}',args.revision) and re.fullmatch('[a-f0-9]{64}',args.sha256)
    assert re.fullmatch('[a-zA-Z0-9][a-zA-Z0-9_-]{0,45}',args.run)
    out=PUBLIC/'runs'/args.run
    out.mkdir(mode=0o700)
    code=Path(__file__).read_bytes()
    archived=PUBLIC/'scripts'/('run-'+digest(code)[:14]+'.py')
    if not archived.exists():
        archived.write_bytes(code)
    assert archived.read_bytes()==code
    row=dict(run=args.run,revision=args.revision,archiveSha256=args.sha256,
             protocol=digest((PUBLIC/'PROTOCOL.md').read_bytes()),fixtureSha256=digest((PUBLIC/'fixture.json').read_bytes()),
             scriptSha256=digest(code),cpuCount=len(os.sched_getaffinity(0)),nice=os.nice(0),status='incomplete')
    try:
        with TemporaryDirectory(prefix='z-',dir=ROOT) as folder:
            global sync_playwright, expect
            os.environ.clear()
            os.environ.update(fresh_env(folder))
            from playwright.sync_api import sync_playwright, expect
            run=Run(args,Path(folder),row,out)
            try:
                run.run()
            finally:
                _,count=installed(args.zip,args.sha256,Path(folder)/'kit',False)
                assert count==row['packageFiles']
                row['installUnchanged']=True
        row['status']='observed-issue' if row['issues'] else 'pass'
    except Exception as exc:
        row['interrupted']=dict(kind=type(exc).__name__,frames=[
            [f.name, f.lineno] for f in traceback.extract_tb(exc.__traceback__) if f.filename==__file__])
    row['end']=stamp()
    report=json.dumps(row,ensure_ascii=False,indent=2)+'\n'
    assert not UNSAFE.search(report)
    (out/'result.json').write_text(report)
    print(args.run,row['status'],row.get('interrupted'),flush=True)
    return 0 if row['status']=='pass' else 1


if __name__=='__main__':
    sys.exit(main())
