"""生成式组织测试共用夹具：临时目录、资源/授权信封样本、状态查询助手。"""
import sys
import tempfile
import unittest
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    __package__ = "genorg"
from .organization import GenerativeOrganization


RESOURCES = [
    {"id": "local-py", "kind": "local-process", "sourceId": "local", "paid": False,
     "capabilities": ["python", "files"], "memoryMb": 40},
    {"id": "free-model", "kind": "model", "sourceId": "free-src", "paid": False, "quotaPool": "free-pool",
     "capabilities": ["python", "files", "review"], "memoryMb": 200},
    {"id": "paid-model", "kind": "model", "sourceId": "paid-src", "paid": True,
     "capabilities": ["python", "files", "review"], "memoryMb": 100},
]
ENVELOPE = {"authoritySeats": ["bing.1", "gong.1", "xing.1", "menxia.1"],
            "allowedActions": ["implement", "research", "build", "verify", "review"],
            "writeScopes": ["work"], "forbiddenPaths": ["work/secret"]}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.ws = self.root / "ws"
        (self.ws / "work").mkdir(parents=True)
        self.state = self.root / "state"
        self.results = self.root / "results"
        self.org = GenerativeOrganization(self.state)
        self.org.configure(resources=RESOURCES)
        self.org.set_workspace_root(self.ws)

    def tearDown(self):
        self.tmp.cleanup()

    def ids(self, goal="g1"):
        return {s["key"]: s["id"] for s in self.org.snapshot(goal)["stations"]}

    def states(self, goal="g1"):
        return {s["key"]: s["state"] for s in self.org.snapshot(goal)["stations"]}


