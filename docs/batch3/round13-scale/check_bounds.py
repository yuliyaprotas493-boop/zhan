"""Exhaust small half-open integer windows against every possible placement."""
from itertools import combinations_with_replacement, product

from report import bounds


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions are required")
    windows = [(a,b,d) for a in range(3) for b in range(a+1,5) for d in range(1,b+1-a)]
    cases = 0
    for chosen in combinations_with_replacement(windows,3):
        rows = [[0,0,0,0,a*1000,b*1000,d] for a,b,d in chosen]
        low,high = bounds(dict(rows=rows, submitNs=0, endNs=5000))
        for starts in product(*(range(a,b+1-d) for a,b,d in chosen)):
            peak = max(sum(s <= t < s+d for s,(_,_,d) in zip(starts,chosen)) for t in range(4))
            assert low <= peak <= high
            cases += 1
    print(f"PASS {cases} placements")
