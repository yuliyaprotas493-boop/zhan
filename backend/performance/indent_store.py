"""Opt-in formatter for the GenOrg state document only. No change to store ordering."""
import ctypes
import json
from pathlib import Path


class StateJson:
    """Narrow binding for the original _Store.save in an isolated process."""
    dumps = staticmethod(json.dumps)
    loads = staticmethod(json.loads)

    def __init__(self, library):
        # The host chooses its own trusted absolute path, never from the job.
        path = Path(library)
        if not path.is_absolute():
            raise ValueError("explicit trusted library path required")
        fn = ctypes.CDLL(str(path)).indent_one
        fn.argtypes = (ctypes.c_char_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t)
        fn.restype = ctypes.c_size_t
        self._format = fn
        self.encoded = self.fallbacks = 0

    def encode_checkpoint(self, obj, **options):
        """Keep the resident Rust formatter output as bytes for SQLite BLOBs."""
        if options == dict(ensure_ascii=False, indent=1, sort_keys=True):
            raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
            # No shared mutable buffer across tasks or threads. Bound temporary memory.
            if len(raw) <= 4*1024*1024:
                size = min(8*1024*1024, len(raw)*3 + 1024)
                buf = ctypes.create_string_buffer(size)
                n = self._format(raw, len(raw), buf, size)
                if 0 < n <= size:
                    self.encoded += 1
                    return buf[:n]
        self.fallbacks += 1
        return json.dumps(obj, **options).encode("utf-8")

    def dump(self, obj, file, **options):
        file.write(self.encode_checkpoint(obj, **options).decode("utf-8"))
