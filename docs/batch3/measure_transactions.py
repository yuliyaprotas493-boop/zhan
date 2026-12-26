"""Count actual GenOrg storage calls without changing any return value."""
import json
from collections import Counter
from unittest.mock import patch
from measure_inventory import sample
from genorg.org_base import _Store


def run(files):
    counts = Counter()

    def observe(fn):
        def call(*args, **kwargs):
            counts[fn.__name__] += 1
            return fn(*args, **kwargs)
        return call

    with patch.object(_Store, "save", observe(_Store.save)), patch.object(_Store, "load", observe(_Store.load)):
        return dict(**sample(files, 8), **counts)


if __name__ == "__main__":
    for size in (40, 99):
        print(json.dumps(run(size)), flush=True)
