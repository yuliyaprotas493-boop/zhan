"""Offline CLI checks with tiny fixtures. No client, model, real asset or account is needed."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
import shlex
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
with patch.object(sys, "path", [str(HERE), str(HERE.parent / "backend"), *sys.path]):
    import zhan_crew_setup as setup
    from stage_e import crewvela_service as service
    from stage_e import offline_assets as assets


class CrewSetup(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory(prefix="PRIVATE ' $() "))).resolve()
        self.engine, self.alternate = [self.folder / name for name in ("中文 4", "7&")]
        self.tools = [self.folder / name for name in ("opencode", "codex", "archive.tgz")]
        for path in self.tools:
            path.write_bytes(b"x")
            path.chmod(0o500)
        self.argv = ["--chat-engine", str(self.engine), "--chat-alternate", str(self.alternate),
                     "--crew-local", *map(str, self.tools), "--crew-calls", "793"]
        self.enterContext(patch.object(setup, "ORIGINALS", [(name, 1) for name, size in setup.ORIGINALS]))
        self.enterContext(patch.object(setup, "_system", return_value=None))
        for target in ("subprocess.Popen", "socket.socket", "os.system", "os.execv"):
            self.enterContext(patch(target, side_effect=AssertionError(target)))

    def run_cli(self, argv, code, *, terminal=False):
        out, err = StringIO(), StringIO()
        out.isatty = lambda: terminal
        with redirect_stdout(out), redirect_stderr(err):
            try:
                result = setup.main(argv)
            except SystemExit as exc:
                result = exc.code
        self.assertEqual(result, code)
        output = out.getvalue() + err.getvalue()
        if not (terminal and code == 0 and "--show-command" in argv):
            for private in ("PRIVATE", "793", str(self.folder)):
                self.assertNotIn(private, output)
        self.assertNotIn("Traceback", output)
        return output

    def test_guide_needs_no_assets(self):
        with patch("os.listdir", side_effect=AssertionError), patch("os.scandir", side_effect=AssertionError):
            guide = self.run_cli([], 0)
            self.assertEqual(guide, self.run_cli(["--help"], 0))
        for text in ("opencode-linux-x64@1.19.6", "@openai/codex@0.180.0-linux-x64", "--coder",
                     "llama-b13721-bin-ubuntu-x64.tar.gz", "原压缩包", "bwrap", "Apache-2.0"):
            self.assertIn(text, guide)

    def test_bad_arguments_never_echo_values(self):
        for argv in (self.argv[:3], self.argv + ["--PRIVATE"], self.argv + ["--crew-calls", "1"],
                     *(self.argv[:-1] + [n] for n in ("PRIVATE", "0", "1001"))):
            self.run_cli(argv, 2)

    def test_rejects_links_relative_control_and_short_files(self):
        link = self.folder / "link"
        link.symlink_to(self.tools[0])
        for bad in ("relative", str(link), str(self.folder / "bad\nline"), str(self.folder / "missing")):
            self.run_cli(self.argv[:5] + [bad] + self.argv[6:], 1)
        empty = self.folder / "empty.tgz"
        empty.touch()
        self.assertIn("llama.cpp", self.run_cli(self.argv[:7] + [str(empty)] + self.argv[8:], 1))

    def test_both_model_fingerprints_are_required(self):
        with patch.object(service, "configure", side_effect=AssertionError):
            self.assertIn("4B", self.run_cli(self.argv, 1))  # real verifier, absent directory
            with patch.object(assets, "verify", return_value={"fingerprint": assets.FINGERPRINT}):
                self.assertIn("7B", self.run_cli(self.argv, 1))

    def models(self):
        pins = {self.engine: assets.FINGERPRINT, self.alternate: assets.CODER_FINGERPRINT}
        self.enterContext(patch.object(assets, "verify", side_effect=lambda path: {"fingerprint": pins[path]}))

    def test_actual_backend_rejects_tiny_files(self):
        self.models()
        with patch("os.access", return_value=True), patch.object(service, "configure", wraps=service.configure) as config:
            self.assertIn("配置未通过", self.run_cli(self.argv + ["--show-command"], 1, terminal=True))
            config.assert_called_once()

    def test_explicit_private_terminal_and_shell_quoting(self):
        self.models()
        before = {p: p.stat().st_mtime_ns for p in self.folder.iterdir()}
        with patch.object(service, "configure") as config:
            self.run_cli(self.argv + ["--show-command"], 2)
            config.assert_not_called()
            self.run_cli(self.argv, 0)
            config.assert_called_once_with(dict(root=self.engine, alternate=self.alternate), self.tools, 793)
            output = self.run_cli(self.argv + ["--show-command"], 0, terminal=True)
            self.assertEqual(shlex.split(output.splitlines()[-1]),
                             ["python3", "-IB", str(setup.START), "start", "--browser", *self.argv])
            config.side_effect = PermissionError(str(self.folder))
            self.run_cli(self.argv, 1)
        self.assertEqual({p: p.stat().st_mtime_ns for p in self.folder.iterdir()}, before)


if __name__ == "__main__":
    main()
