"""Compare the *same six* settled calls under the old and revised list gate.

The v23 result is a read-only counterfactual. Never writes a decision or signs it.
"""
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"round22-audit"))
from delivery_audit import HERE, Review, authorize, read
from stage_e.local_author import propose, RepeatedBehavior
from stage_e.offline_inference import decode, request


def run(root):
    goal = root / "work/goals/g-f7f1a26f2f"
    reviewer = HERE/"reviewer-v21v22.json"
    old = Review(goal/"mandate.json",reviewer)
    authorize(old,historical=True)
    assert old.mandate["authorVersion"]==22 and len(old.files)==32
    _,first,_=old.trial(1,"")
    _,second,_=old.trial(2,first["reason"])
    assert first["decision"]==second["decision"]=="revise"
    assert read(goal/"development-stop.json")==dict(reason="rejected")
    assert not (goal/"meta.json").exists() and not (goal/"acceptance.json").exists()
    print("v22: both signed returns verified, original status rejected")
    r = Review(goal/"mandate.json",reviewer)
    authorize(r,historical=True)
    files={name:data.decode() for name,data in r.files.items()}
    replies=[]
    for attempt in (1,2):
        def replay(system,user,schema,limit):
            ctrl=request(system,user,schema,limit,engine=r.policy["engine"])
            unit=f"proposal-{attempt}-{len(replies)%3+1}"
            previous=r.proposal_call(unit,ctrl)
            replies.append(unit)
            return decode(previous)
        try:
            result=propose(r.body["text"],files,replay,version=23,
                           **({} if attempt==1 else dict(previous=result,feedback=first["reason"])))
        except RepeatedBehavior:
            assert attempt==2 and len(replies)==6
            print("v23 replay: same first patch, repeated list operation blocked before resubmission")
            print("No model invocation or decision made. User acceptance unchanged.")
            return
        assert attempt==1 and len(replies)==3
        stored=r.rec("proposal",read(goal/"proposal-1.json"))["result"]
        assert result["edits"]==stored["edits"] and result["acceptance"]==stored["acceptance"]
    raise AssertionError("the second patch should be rejected")


if __name__=="__main__":
    assert __debug__
    run(Path(sys.argv[1]))
