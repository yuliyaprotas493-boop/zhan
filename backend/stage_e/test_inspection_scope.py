"""Interactions with the pinned parser, without starting a project or a model."""
from concurrent.futures import ThreadPoolExecutor
from unittest import TestCase, mock

from . import edit_transition
from . import form_map
from . import ts_preflight as tool
from .test_edit_transition import SAMPLE
from .test_form_map import SINGLE


class InspectionTests(TestCase):
    def test_scoped_reuse_never_retains_sources_or_authorizes(self):
        files = {"ui.tsx": SAMPLE}
        def editor():
            return edit_transition.targets(files,"调整架位")[0]
        with mock.patch.object(tool.subprocess,"run",wraps=tool.subprocess.run) as run:
            with self.assertRaisesRegex(RuntimeError,"stop"):
                with tool.inspection_scope():
                    original = editor()
                    with tool.inspection_scope():
                        copy = editor()
                    self.assertEqual(run.call_count,1)
                    copy["fieldHints"].clear()
                    self.assertEqual(editor(),original)
                    self.assertEqual(form_map.forms(files,"调整架位"),[])
                    self.assertEqual(form_map.forms(files,"调整架位"),[])
                    self.assertEqual(run.call_count,2)
                    with ThreadPoolExecutor(max_workers=1) as pool:
                        self.assertEqual(pool.submit(editor).result(),original)
                    self.assertEqual(run.call_count,3)
                    files["ui.tsx"] = "\n"+SAMPLE
                    self.assertEqual(editor()["line"],original["line"]+1)
                    self.assertEqual(run.call_count,4)
                    raise RuntimeError("stop")
            self.assertIsNone(tool._parses.get())
            files["ui.tsx"] = SAMPLE
            self.assertEqual(editor(),original)
            self.assertEqual(run.call_count,5)
            for call in run.call_args_list:
                self.assertNotIn(b"ui.tsx",call.kwargs["input"])

    def test_fresh_tool_identity_and_failed_probe(self):
        files = {"note.tsx":SINGLE}
        def lookup():
            return form_map.forms(files,"寄出")
        with tool.inspection_scope(), mock.patch.object(
                tool.subprocess,"run",wraps=tool.subprocess.run) as run:
            with mock.patch.object(tool,"_credentials",side_effect=[b"a",b"b",b"a",b"a",b"a"]):
                self.assertTrue(lookup())
                self.assertTrue(lookup())
                self.assertTrue(lookup())
                self.assertEqual(run.call_count,2)
            with mock.patch.object(tool,"_node",return_value=None):
                self.assertEqual(lookup(),[])
            with mock.patch.object(tool.subprocess,"run",side_effect=OSError):
                self.assertEqual(lookup(),[])
            self.assertTrue(lookup())
            self.assertEqual(run.call_count,3)
            self.assertIsNone(tool.inspect_caption(files,"寄出","--not-analyzer"))
