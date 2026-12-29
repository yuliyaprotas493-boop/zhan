"""Build the self-contained guide from the checked-in, unmodified trial screenshots."""
import argparse
from base64 import b64encode
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SHOTS = {
    "d78ab53": "01-first 02-found 03-default 04-saved 05-related 06-reminder 07-continued "
               "09-off 11-confirm 13-one-click 14-history 15-no-reminder",
    "c5f4fd6": "03-default",
    "80030e8": "13-one-click",
}


def build() -> str:
    images = {}
    for version, names in SHOTS.items():
        folder = HERE / "evidence" / version
        for width in (320, 390, 1366):
            result = json.loads((folder / f"result-{width}.json").read_bytes())
            if not (result["revision"].startswith(version) and result["width"] == width
                    and result["connections"] == 4 and result["continuedInOriginal"]
                    and result["stopped"] and result["absentAfterWithdrawalAndRestart"]
                    and not result["recallWithoutTrigger"] and result["triggerDefaultedToChoice"]
                    and result["titleVisibleAfterOneClick"] == (version == "d78ab53")
                    and len(result["clicksAfterConnection"][0]) == 15
                    and {r for session in result["posts"] for r in session} == {"deliberations", "events"}):
                raise ValueError(f"Check the trial record for {version}, {width}")
        for name in names.split():
            raw = (folder / (name + ".png")).read_bytes()
            if raw[:8] != b"\x89PNG\r\n\x1a\n" or raw[16:24] != bytes.fromhex("00000186 0000034c"):
                raise ValueError(f"Expected a 390 × 844 PNG for {name}")
            key = ("" if version == "d78ab53" else "old-") + name[:2]
            images[key] = [version, "data:image/png;base64," + b64encode(raw).decode("ascii")]
    template = (HERE / "guide.html.in").read_text(encoding="utf-8")
    return template.replace("/*SCREENSHOTS*/", json.dumps(images, separators=(",", ":"))) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.write_bytes(build().encode("utf-8"))
