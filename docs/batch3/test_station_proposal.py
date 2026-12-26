"""Run explicitly after applying genorg-check-station.patch."""
from unittest.mock import patch
from genorg.test_org_support import Base, ENVELOPE


class Station(Base):
    def setUp(self):
        super().setUp()
        self.org.open_goal("g1", 1, ENVELOPE)
        self.org.apply_proposal("g1", {"stations": [
            dict(key="builder", authoritySeat="gong.1", actions=["build"], owns=["work/a"])]})
        self.sid = self.ids()["builder"]
        self.assertTrue(self.org.activate(self.sid)["ok"])
        self.generation = self.org.snapshot()["stations"][0]["generation"]

    def check(self, *paths):
        return self.org.check_station("g1", self.sid, 1, self.generation, paths)

    def test_read_only_and_denials(self):
        with patch.object(self.org.store, "save", side_effect=AssertionError):
            self.assertTrue(self.check("work/a/x", "work/a/y"))
            self.assertFalse(self.check("work/a", "work/ab"))
            self.assertFalse(self.check())
            self.assertFalse(self.org.check_station("g1", self.sid, 2, self.generation, ["work/a"]))
            self.generation += 1
            self.assertFalse(self.check("work/a"))

    def test_expiry_survives_denial(self):
        self.org.clock = lambda: 10**12
        self.assertFalse(self.check("work/a"))
        self.assertEqual(self.states()["builder"], "expired")

    def test_silent_changes_survive_denial(self):
        def seed(doc, events, now):
            doc["stations"][self.sid]["pid"] = 99999999
            doc["limits"]["boardWindow"] = 1
            doc["board"] = [1, 2]
        self.org._tx(seed)
        self.assertFalse(self.check("work/b"))
        with self.org.store.locked():
            doc = self.org.store.load()
        self.assertEqual(doc["board"], [2])
        self.assertIsNotNone(doc["stations"][self.sid]["exitedSeenAt"])

    def test_denial_never_retries_an_older_authority(self):
        from types import SimpleNamespace
        from stage_e.org_bridge import station
        ticket = SimpleNamespace(goal_id="g1", station=self.sid, revision=1,
                                 station_generation=self.generation, outputs=("work/a",))
        with patch.object(self.org, "snapshot", side_effect=AssertionError):
            self.assertTrue(station(self.org, ticket))
            for result in (False, None, {"ok": True}, 1):
                with patch.object(self.org, "check_station", return_value=result):
                    self.assertFalse(station(self.org, ticket))
            with patch.object(self.org, "check_station", side_effect=OSError):
                with self.assertRaises(OSError):
                    station(self.org, ticket)
