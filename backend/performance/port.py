"""Independent full reads of trusted host workspaces. No client paths or metadata shortcuts."""
from pathlib import Path
from batch2_protocol import Port, Refusal, digest
from stage_g.artifacts import tree_hashes


class ManifestPort(Port):
    role = "E"
    required = ("resolve", "store", "workspace")

    def run(self, op, key, data):
        path = Path(self.deps["workspace"](key.copy(), data["workspace_ref"]))
        if not path.is_dir() or path.resolve() != path:
            raise Refusal("INVALID_WORKSPACE")
        current = tree_hashes(path)
        result = dict(artifact_digest=digest(current), manifest_ref=self.deps["store"]("manifest",current))
        if op == "verify":
            result["matched"] = (result["artifact_digest"] == data["artifact_digest"]
                                 and self.deps["resolve"](data["manifest_ref"]) == current)
        return result


def build_port(*, root, deps):
    return ManifestPort(root,deps)
