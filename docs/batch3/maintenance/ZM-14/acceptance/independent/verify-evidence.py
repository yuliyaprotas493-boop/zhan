"""Check original outputs, including the intentional differences recorded between candidates."""
from pathlib import Path
import json
import re
def evidence(stem, expected):
    assert Path(stem+".status").read_text().strip() == str(expected)
    return Path(stem+".txt").read_text()
s1=evidence("run-01",1)
s2=evidence("run-02",0)
assert "Candidate 6f411f17ed45d1c529af24e0c6db07d98b27b249" in s1
assert "Candidate 177b80cb1f135de70c5184186152f9e36e895195" in s2
for s in [s1,s2]:
    assert "Ran 15 tests" in s and "Ran 9 tests" in s
    assert re.findall(r"^test_(\d\d)_",s,re.M)==[f"{n:02}" for n in range(1,25)]
    assert "orders 独审结果未知，实际用量未知，不会重派或交付" in s
assert "FAILED (errors=1)" in s1 and "KeyError: 'status'" in s1
assert s2.count("\nOK\n")==2 and "FAILED" not in s2
assert s1.splitlines()[3:6]==s2.splitlines()[3:6]
print("Unchanged criteria and test script hashes. Initial 23/24, corrected 24/24.")
for version in ("01","02"):
    f=evidence("followup-"+version,0)
    assert "Ran 3 tests" in f and "\nOK\n" in f
    print(f.split("malformed meta API")[-1].strip())
    assert ("KeyError" in f)==(version=="01")
    data=evidence("check-pause-"+version,0)
    stages={name:json.loads(payload) for name,payload in (line.split(" ",1) for line in data.splitlines())}
    assert list(stages)==["pre","registered","paused","resumed","blocked"]
    for name,item in stages.items():
        expected=version=="02" or name not in ("paused","blocked")
        assert item["acceptedByParser"] is expected
        if name=="pre":
            assert "unresolved" not in item and item["flags"]==[]
        else:
            assert item["unresolved"]==dict(attempt=1)
            assert len(item["flags"])==1
            if expected:
                assert all(word in item["flags"][0] for word in ("结果未知","用量未知","不会自动重发或交付"))
            else:
                assert "中断声明不符" in item["flags"][0]
    print(version,"projection accepted",",".join(name for name,item in stages.items() if item["acceptedByParser"]))
print("Verified both runs and projections.")
quota=evidence("quota-02",0)
assert quota.count("409 orderLimitReached True")==3 and quota.count("用量未知")==2
print("Order cap preserved before, after, and after reopening.")
