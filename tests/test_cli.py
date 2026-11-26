"""Offline tests: no LabVIEW needed.  python -m unittest discover tests"""
import io
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from vi_scripter import cli, install, mcp  # noqa: E402


class Parsing(unittest.TestCase):
    def test_batch_keeps_backslashes_and_quotes(self):
        text = "# comment\nset 'C:\\a b\\x.vi' \"Numeric 2\" 3\n\nrun C:\\x.vi\n"
        self.assertEqual(cli.parse_batch(text),
                         [["set", "C:\\a b\\x.vi", "Numeric 2", "3"], ["run", "C:\\x.vi"]])

    def test_bad_commands_are_rejected(self):
        for op in (["nope"], ["move", "C:\\x.vi"], ["get", "C:\\x.vi", "a\tb"]):
            with self.assertRaises(cli.UsageError):
                cli.prepare(op, local=False)

    def test_remote_paths_must_be_windows_absolute(self):
        for path in ("x.vi", "/tmp/x.vi", "\\x.vi"):
            with self.assertRaises(cli.UsageError):
                cli.prepare(["state", path], local=False)
        self.assertEqual(cli.prepare(["state", "C:\\x.vi"], local=False), ["state", "C:\\x.vi"])

    def test_local_paths_become_absolute_only_where_they_are_paths(self):
        op = cli.prepare(["create", "control", "x.vi", "3"], local=True)
        self.assertEqual(op[1], "control")
        self.assertTrue(Path(op[2]).is_absolute())
        self.assertEqual(op[3], "3")


class Config(unittest.TestCase):
    def test_non_windows_needs_a_guest_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(cli.UsageError):
                cli.load_config({"XDG_CONFIG_HOME": tmp, "VI_SCRIPTER_DIR": tmp}, windows=False)
            config = cli.load_config(
                {"XDG_CONFIG_HOME": tmp, "VI_SCRIPTER_DIR": tmp, "VI_SCRIPTER_GUEST_DIR": "Z:\\vi-scripter",
                 "VI_SCRIPTER_START": "python3 'a b.py' vm"}, windows=False)
        self.assertEqual(config["start"], ["python3", "a b.py", "vm"])


class Protocol(unittest.TestCase):
    def answer(self, status, reply=None):
        """Run cli.call against a fake agent that replies with the given status."""
        with tempfile.TemporaryDirectory() as tmp:
            rpc = Path(tmp) / "rpc"
            rpc.mkdir()

            def agent():
                request = rpc / "req.txt"
                while not request.exists():
                    time.sleep(0.01)
                lines = request.read_text().splitlines()
                request.unlink()
                (rpc / "res.txt").write_text(f"{reply or lines[1]}\nEND {status} {lines[0]}\n")

            thread = threading.Thread(target=agent)
            thread.start()
            out = io.StringIO()
            code = cli.call({"dir": Path(tmp)}, [["state", "C:\\x.vi"]], out)
            thread.join()
        return code, out.getvalue()

    def test_exported_files_become_local_paths(self):
        code, out = self.answer("ok", "@out/a_1/vid.png")
        self.assertEqual(code, 0)
        self.assertTrue(Path(out.strip()).parts[-3:] == ("out", "a_1", "vid.png"), out)

    def test_status_becomes_exit_code(self):
        self.assertEqual(self.answer("ok"), (0, "state\tC:\\x.vi\n"))
        self.assertEqual(self.answer("fail")[0], 1)


class Mcp(unittest.TestCase):
    def talk(self, *messages):
        out = io.StringIO()
        mcp.serve(io.StringIO("".join(m + "\n" for m in messages)), out)
        return [json.loads(line) for line in out.getvalue().splitlines()]

    def test_handshake_and_errors(self):
        replies = self.talk(
            '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18"}}',
            '{"jsonrpc":"2.0","method":"notifications/initialized"}',
            '{"jsonrpc":"2.0","id":2,"method":"tools/list"}',
            '{"jsonrpc":"2.0","id":3,"method":"nope"}',
            'not json')
        self.assertEqual([r.get("id") for r in replies], [1, 2, 3, None])
        self.assertEqual(replies[0]["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual([t["name"] for t in replies[1]["result"]["tools"]], ["vi_commands", "vi_image"])
        self.assertEqual(replies[2]["error"]["code"], -32601)
        self.assertEqual(replies[3]["error"]["code"], -32700)

    def test_bad_command_is_a_tool_error_not_a_crash(self):
        with mock.patch.object(cli, "load_config", return_value={"dir": Path("."), "guest_dir": "Z:\\x"}):
            result = mcp.call_tool("vi_commands", {"commands": "nope"})
        self.assertTrue(result["isError"])
        self.assertIn("unknown command", result["content"][0]["text"])


class Install(unittest.TestCase):
    def test_keeps_other_servers_and_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "claude_desktop_config.json"
            path.write_text('{"theme": "dark", "mcpServers": {"other": {"command": "x"}}}', encoding="utf-8")
            install.add_to_app(Path(tmp))
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["theme"], "dark")
            self.assertEqual(sorted(data["mcpServers"]), ["other", "vi-scripter"])
            self.assertEqual(data["mcpServers"]["vi-scripter"]["args"], ["-m", "vi_scripter", "mcp"])
            self.assertIn("other", path.with_name(path.name + ".bak").read_text(encoding="utf-8"))

    def test_never_overwrites_a_broken_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "claude_desktop_config.json"
            path.write_text("{not json", encoding="utf-8")
            with self.assertRaises(ValueError):
                install.add_to_app(Path(tmp))
            self.assertEqual(path.read_text(encoding="utf-8"), "{not json")


if __name__ == "__main__":
    unittest.main()
