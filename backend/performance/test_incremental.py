import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from genorg.org_base import SCHEMA
from .atomic_state import StateJournal
from .incremental import project
from .pack import capture, materialize


class Incremental(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        src = self.root / "src"
        (src / "d").mkdir(parents=True)
        for name in ("d/a", "b"):
            (src / name).write_bytes(b"same")
        self.base = capture(src, lambda *_: ())

    def test_closed_projection_and_final_pair(self):
        view = project(self.base, self.base.key, reads=["d/a"])
        self.assertEqual([m[0] for m in view.meta], [".", "d", "d/a"])
        updated = project(self.base, self.base.key, writes=["b"], changes={"b": b"new"})
        self.assertNotEqual(updated.key, self.base.key)
        left, right = self.root/"l", self.root/"r"
        materialize(updated, updated.key, left, right)
        (left/"b").write_bytes(b"tampered")
        self.assertEqual((right/"b").read_bytes(), b"new")
        self.assertEqual((right/"d/a").read_bytes(), b"same")
        self.assertEqual(self.base.contents, (b"same",))

    def test_deny(self):
        for args in [dict(reads=["../b"]), dict(reads=["d"]), dict(changes={"b": b"x"}),
                     dict(writes=["b"], changes={"b": bytearray()}),
                     dict(writes=["b"], changes={"b": b"x"}, reads=["b"])]:
            with self.assertRaises(ValueError):
                project(self.base, self.base.key, **args)
        with self.assertRaises(ValueError):
            project(self.base, "stale")

    def test_during_encode_competing_writer_wins(self):
        other = StateJournal(self.root, json)
        self.addCleanup(other.close)
        doc = dict(schema=SCHEMA, revision=0, seq=0)

        class Formatter:
            @staticmethod
            def dump(*args, **kwargs):
                other.save(dict(doc, winner=True), [])
                json.dump(*args, **kwargs)

        first = StateJournal(self.root, Formatter)
        self.addCleanup(first.close)
        with self.assertRaisesRegex(ValueError, "stale"):
            first.save(doc, [])
        self.assertEqual(doc["revision"], 0)
        self.assertTrue(first.load()["winner"])
