"""Describe the actual bound source snippets independently of each received model answer."""
from delivery_audit import *
from stage_e.offline_inference import decode
import sys
r=Review(*map(Path,sys.argv[1:3]));authorize(r,historical=True)
assert r.mandate['authorVersion']==32 and r.revision.startswith("87f4447")
for u in sorted(r.folder.glob("proposal-*-*")):
    b=read(u/"bound.json")
    req=parse(r.rec("context",b["context"])["text"])
    k=b["key"]
    packet=raw(r.pr/"units"/digest(k)/"runtime/receipts"/(k["invocation_id"]+".json"))
    assert parse(packet)["request"]==digest(req)
    a=decode(parse(packet)["raw"])
    print(u.name,"request",digest(req),"receipt",sha(packet))
    anchors={}
    for line in req["prompt"].splitlines():
        hit=re.fullmatch(r"(L[0-9]+)\|(.*)",line)
        if hit:
            token,src=hit.groups()
            src=src.removesuffix("<|im_end|>")
            anchors[token]=src
            matches=[(path,n) for path,data in r.files.items()
                     for n,v in enumerate(data.decode().splitlines(),1) if v==src]
            print(token,repr(src),matches[:4],"count",len(matches))
    for change in a.get("edits",[]):
        tag=change["line"]
        print("Edit",tag,change["action"],"known",tag in anchors,"exact original text",anchors.get(tag)==change.get("code"))
