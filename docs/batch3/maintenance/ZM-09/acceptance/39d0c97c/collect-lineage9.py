"""Mobile installation check on frozen isolated ZM-09 guides. Use an empty output directory."""
import sys, json
from pathlib import Path
from contextlib import contextmanager
from zipfile import ZipFile
from playwright.sync_api import expect
from test_zhan_personal_intake import shot
import test_zhan_version_candidate_qa as qa

out = Path(sys.argv[4]).resolve().parent
session, begin, review, workspace = qa.session, qa.open_version, qa.check_review, qa.check_workspace
receive, patches, restart = qa.receive, qa.check_patches, qa.cold_reopen
seen=[]
sizes=[]
def capture(page, name):
    assert not (out / f"{name}.png").exists()
    shot(page, out / f"{name}.png")
    sizes.append(dict(name=name, **page.viewport_size))

@contextmanager
def mobile(app, home, browser, width, report, target, *, watcher):
    with session(app, home, browser, 390, report, out, watcher=watcher) as w:
        yield w

def open_version(w, parent, case, row):
    page = w.page
    entry = qa.button(page, qa.BEGIN)
    expect(entry).to_be_visible(timeout=60000)
    before = list(w.posts)
    entry.scroll_into_view_if_needed()
    capture(page, "01-first")
    entry.click()
    dialog=page.get_by_role("dialog", name=qa.BEGIN, exact=True)
    expect(dialog.get_by_label("续修工程名称")).to_be_visible()
    capture(page, "02-name")
    qa.button(dialog, "取消").click()
    expect(entry).to_be_visible()
    assert before == w.posts
    row["cancelNoWrite"] = True
    return begin(w, parent, case, row)

def check_review(panel, item, left):
    result=review(panel, item, left)
    capture(panel.page, "03-review" if left else "06-reopen")
    return result

def check_workspace(page, goal):
    result=workspace(page, goal)
    capture(page, "07-cold" if len(seen)==2 else "04-child")
    return result

def collect(w, project, home, cli, view, case, gid, row, versions):
    receive(w, project, home, cli, view, case, gid, row, versions)
    n=len(seen)+1
    copy=out/f"version{n}"
    copy.mkdir()
    for name, digest in row["downloads"].items():
        data=(home/gid/name).read_bytes()
        assert qa.digest(data)==digest
        (copy/name).write_bytes(data)
    key=(home/"reviewer-public.json").read_bytes()
    if n==1:
        (out/"reviewer-public.json").write_bytes(key)
    else:
        assert n==2 and (out/"reviewer-public.json").read_bytes()==key
        target=w.page.get_by_role("dialog")
        for detail in (qa.TITLE,seen[0]["goal"],"本单第 1 版"):
            expect(target).to_contain_text(detail)
        capture(w.page, "05-delivery")
    result=cli("verify","--packet",copy/"proof.zip","--reviewer",out/"reviewer-public.json")
    with ZipFile(copy/"proof.zip") as proof:
        assert sum(k.endswith(".sig") for k in proof.namelist())==result["reviewSignatures"]==row["receiptCount"]
        assert not json.loads(proof.read("evidence.json")).get("modelReview")
    seen.append(dict(goal=gid,reviewSignatures=result["reviewSignatures"],package=result["package"]))

def preserve_patches(w, home, kit, case, row):
    patches(w, home, kit, case, row)
    for name, expected in row["patches"].items():
        data=(kit/name).read_bytes()
        assert qa.digest(data)==expected
        (out/"version2"/name).write_bytes(data)

def cold_reopen(w, parent, child, row):
    restart(w,parent,child,row)
    for detail in (qa.TITLE,seen[0]["goal"],"本单第 1 版"):
        expect(w.page.get_by_role("dialog")).to_contain_text(detail)
    capture(w.page, "08-returned")
    assert len(seen)==2 and row["rollbackEqualFirst"] and row["cancelNoWrite"]
    row.update(mobile=sizes,proofs=seen,reviewerSha256=qa.digest((out/"reviewer-public.json").read_bytes()))

qa.session=mobile
qa.open_version=open_version
qa.check_review=check_review
qa.check_workspace=check_workspace
qa.receive=collect
qa.check_patches=preserve_patches
qa.cold_reopen=cold_reopen
qa.run(Path(sys.argv[1]).resolve(),Path(sys.argv[4]),sys.argv[2],sys.argv[3],qa.scenario)
print("Same approved bytes and unchanged check files, one isolated first receipt, no second acceptance.")
