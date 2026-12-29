"""XDG app data may use a dot ancestor. Reviewer originals and materials stay strict."""
from io import BytesIO
from unittest import TestCase
from zipfile import ZipFile

from verification import delivery_packet, review_mandate
from . import engineering, test_engineering_acceptance, work_site


class SealedSamples(TestCase):
    def setUp(self):
        self.f=f=test_engineering_acceptance.EngineeringAcceptance()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.host.close()
        f.data=f.home/".local"/"share"/"zhan"/"projects"/"a7"
        f.data.parent.mkdir(parents=True)
        f.work=f.data/"work"
        self.config=engineering.settings(f.data,f.src,f.author.home/"public.json",
                                         f.reviewer.home/"public.json",2)

    def reopen(self):
        return engineering.settings(self.f.data,None,None,None,None)

    def test_operator_and_independent_review_use_the_sealed_copy(self):
        f=self.f
        self.assertEqual(self.reopen(),self.config)
        f.host=f.open_host(f.work)
        f.deliver(2)
        f.verify()
        request=dict(f.body,trial=f.trial)
        packet=f.post("proof",request)
        # Owner download knows the exact internal copy. An offline reviewer
        # must still bring a separate, non-hidden source directory.
        with self.assertRaises(ValueError):
            delivery_packet.trial_copy(packet,f.reviewer.person,f.data/"samples",f.home/"refused")
        with ZipFile(BytesIO(f.post("trial-copy",request))) as archive:
            self.assertEqual(archive.namelist(),["project/one.txt","project/two.txt"])
            for item in archive.namelist():
                self.assertEqual(archive.read(item),b"after\n")
        self.assertFalse((f.home/"refused").exists())
        self.assertFalse((f.folder/"acceptance.json").exists())

    def test_no_exception_for_arbitrary_originals_or_hidden_materials(self):
        folder=self.f.data/"samples"
        with self.assertRaises(ValueError):
            review_mandate.reference(folder)
        with self.assertRaises(ValueError):
            work_site.materials(folder)
        with self.assertRaises(ValueError):
            work_site.materials(self.f.data, sealed=True)
        hidden=folder/".notes"
        hidden.write_text("must never be a source")
        with self.assertRaises(ValueError):
            self.reopen()
        hidden.unlink()
        (folder/"one.txt").write_bytes(b"changed\n")
        with self.assertRaises(ValueError):
            self.reopen()

    def test_private_directory_and_existing_metadata_required(self):
        folder=self.f.data/"samples"
        folder.chmod(0o755)
        with self.assertRaises(ValueError):
            self.reopen()
        folder.chmod(0o700)
        (self.f.data/"project.json").rename(self.f.data/"absent")
        with self.assertRaises((ValueError,FileNotFoundError)):
            work_site.materials(folder,sealed=True)
