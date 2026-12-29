"""A signed change plus the exact untouched sources produce the same offline and V9 trial."""
from hashlib import sha256
from io import BytesIO
from unittest import TestCase
from zipfile import ZipFile

from batch2_protocol import Refusal
from verification import delivery_packet
from . import test_engineering_acceptance as fixture


class TrialCopy(TestCase):
    def setUp(self):
        self.f=f=fixture.EngineeringAcceptance()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.deliver()
        self.body=dict(f.body,trial=f.trial)

    def test_browser_copy_and_offline_reconstruction_do_not_apply_or_accept(self):
        f=self.f
        f.post("trial-copy",self.body,status=403)
        f.verify()
        for auth in (None,"Bearer test-reviewer","Bearer test-engineer"):
            f.post("trial-copy",self.body,status=403,auth=auth)
        for patch in (dict(options={}),dict(trial="0"*64),dict(capsuleSha256="0"*64)):
            f.post("trial-copy",dict(self.body,**patch),status=403)
        self.assertEqual(f.host.view(f.gid)["development"]["trialSourceCount"],2)
        original=f.post("proof",self.body)
        raw=f.post("trial-copy",self.body)
        with ZipFile(BytesIO(raw)) as bundle:
            self.assertEqual(bundle.namelist(),["project/one.txt","project/two.txt"])
            self.assertEqual(bundle.read("project/one.txt"),b"after\n")
            self.assertEqual(bundle.read("project/two.txt"),b"before\n")
            self.assertTrue(all(info.external_attr>>16==0o100600 for info in bundle.infolist()))
        dest=f.home/"independent"
        summary=delivery_packet.trial_copy(original,f.reviewer.person,f.src,dest)
        self.assertEqual(summary["goal"],f.gid)
        self.assertEqual(summary["trial"],f.trial)
        self.assertEqual(summary["trialArchiveSha256"],sha256(raw).hexdigest())
        self.assertEqual((summary["sourceCount"],summary["changedCount"]),(2,1))
        self.assertEqual((dest/"one.txt").read_bytes(),b"after\n")
        self.assertEqual((dest/"two.txt").read_bytes(),b"before\n")
        (dest/"one.txt").write_bytes(b"my changes")
        with self.assertRaises(ValueError):
            delivery_packet.trial_copy(original,f.reviewer.person,f.src,dest)
        self.assertEqual((dest/"one.txt").read_bytes(),b"my changes")
        self.assertEqual(f.post("trial-copy",self.body),raw)
        self.assertEqual(f.post("proof",self.body),original)
        for root in (f.src,f.data/"samples"):
            for name in ("one.txt","two.txt"):
                self.assertEqual((root/name).read_bytes(),b"before\n")
        f.no_acceptance()

    def test_unmodified_files_and_independent_identity_are_mandatory(self):
        f=self.f
        f.verify()
        packet=f.post("proof",self.body)
        dest=f.home/"not-created"
        for data,trust in ((packet,f.author.person),(packet[:-1],f.reviewer.person)):
            with self.assertRaises(ValueError):
                delivery_packet.trial_copy(data,trust,f.src,dest)
            self.assertFalse(dest.exists())
        with self.assertRaises(ValueError):
            delivery_packet.trial_copy(packet,f.reviewer.person,f.src,f.src/"nested")
        self.assertFalse((f.src/"nested").exists())
        (f.src/"two.txt").write_text("This unrelated file changed.")
        with self.assertRaises((ValueError,Refusal)):
            delivery_packet.trial_copy(packet,f.reviewer.person,f.src,dest)
        self.assertFalse(dest.exists())
        (f.data/"samples"/"two.txt").write_text("different")
        f.post("trial-copy",self.body,status=403)
        f.no_acceptance()
