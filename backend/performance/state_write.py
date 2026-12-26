"""Isolated GenOrg store experiment. Preserve lock, revision, bytes and both fsync calls."""
import json
import os
import tempfile

from genorg.org_base import _Store


class EncodedStore(_Store):
    """The host still executes save inside its original locked transaction."""

    def save(self, doc, new_events):
        doc["revision"] = int(doc.get("revision", 0)) + 1
        payload = json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=True).encode("utf-8")
        events = "".join(json.dumps(e, ensure_ascii=False, sort_keys=True) + "\n"
                         for e in new_events).encode("utf-8")
        with tempfile.NamedTemporaryFile(dir=self.root, delete=False) as f:
            name = f.name
            try:
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
                f.close()
                os.replace(name, self.state)
            finally:
                if os.path.exists(name):
                    os.unlink(name)
        if events:
            with open(self.events, "ab") as f:
                f.write(events)
                f.flush()
                os.fsync(f.fileno())
