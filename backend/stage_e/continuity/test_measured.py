from concurrent.futures import ThreadPoolExecutor
import sys
import unittest

from .measured import run_measured


def measure(code, **kw):
    return run_measured([sys.executable, "-I", "-B", "-c", code], **kw)


class InvocationMeasurement(unittest.TestCase):
    def test_distinct_invocations_have_distinct_watermarks(self):
        high = measure("a=bytearray(96*1024*1024)")
        low = measure("print(1)")
        self.assertGreater(high["children_maxrss_bytes"], 90*1024**2)
        self.assertGreater(low["peak_tree_rss_bytes"], 1024**2)
        self.assertLess(low["children_maxrss_bytes"], high["children_maxrss_bytes"])
        for run in (low, high):
            self.assertEqual(run["peak_tree_rss_bytes"], max(run["children_maxrss_bytes"], run["sampled_tree_rss_bytes"]))

    def test_drain_both_output_streams_before_wait(self):
        r = measure("import sys; print('x'*500000+'fin'); print('y'*500000+'end',file=sys.stderr)", timeout=4)
        self.assertEqual(r["exit_code"], 0)
        self.assertEqual(r["stdout_tail"], "x"*3996+"fin\n")
        self.assertEqual(r["stderr_tail"], "y"*3996+"end\n")

    def test_timeout_and_nonzero_exit(self):
        r = measure("import time; time.sleep(10)", timeout=.1)
        self.assertTrue(r["timed_out"])
        self.assertLess(r["exit_code"], 0)
        r = measure("raise SystemExit(23)")
        self.assertFalse(r["timed_out"])
        self.assertEqual(r["exit_code"], 23)

    def test_parallel_reaping_is_bound_to_invocation(self):
        def probe(i):
            run = measure(f"print({i}); raise SystemExit({i})")
            return run["stdout_tail"].strip(), run["exit_code"]
        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(list(pool.map(probe, range(12))), [(str(i), i) for i in range(12)])
