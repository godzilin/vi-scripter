"""Register the MCP server in the Claude app and in Claude Code."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

NAME = "vi-scripter"
TARGETS = ("claude-app", "claude-code")


def server_entry():
    return {"command": sys.executable, "args": ["-m", "vi_scripter", "mcp"]}


def importable():
    """The apps start Python from anywhere, so the package must be installed (not just on PYTHONPATH)."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    return subprocess.run([sys.executable, "-c", "import vi_scripter"], cwd=str(Path.home()), env=env,
                          capture_output=True).returncode == 0


def app_folders(env=os.environ):
    """Settings folders of the Claude desktop app that exist on this computer."""
    folders = []
    if os.name == "nt":
        if env.get("APPDATA"):
            folders.append(Path(env["APPDATA"]) / "Claude")
        # The Microsoft Store build keeps its settings inside its package folder.
        if env.get("LOCALAPPDATA"):
            folders += Path(env["LOCALAPPDATA"], "Packages").glob("Claude_*/LocalCache/Roaming/Claude")
    elif sys.platform == "darwin":
        folders.append(Path.home() / "Library/Application Support/Claude")
    else:
        folders.append(Path(env.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "Claude")
    return [folder for folder in folders if folder.is_dir()]


def add_to_app(folder):
    """Add the server to claude_desktop_config.json, keeping everything else in it."""
    path = folder / "claude_desktop_config.json"
    data = {}
    if path.exists():
        original = path.read_text(encoding="utf-8-sig")
        try:
            data = json.loads(original) if original.strip() else {}
        except ValueError as error:
            raise ValueError(f"{path} is not valid JSON, not touching it: {error}")
        if not isinstance(data, dict) or not isinstance(data.get("mcpServers", {}), dict):
            raise ValueError(f"{path} has an unexpected structure, not touching it")
        path.with_name(path.name + ".bak").write_text(original, encoding="utf-8")
    data.setdefault("mcpServers", {})[NAME] = server_entry()
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
    return path


def add_to_code(claude):
    entry = server_entry()
    subprocess.run([claude, "mcp", "remove", "--scope", "user", NAME], capture_output=True)
    done = subprocess.run([claude, "mcp", "add", "--scope", "user", NAME, "--", entry["command"], *entry["args"]],
                          capture_output=True, text=True)
    if done.returncode:
        raise ValueError(f"claude mcp add failed: {(done.stderr or done.stdout).strip()}")


def install(targets=TARGETS):
    unknown = [t for t in targets if t not in TARGETS]
    if unknown:
        raise ValueError(f"unknown target: {unknown[0]} (use {' or '.join(TARGETS)})")
    if not importable():
        raise ValueError("vi-scripter is not installed in this Python: run `pip install .` first")
    done = 0
    if "claude-app" in targets:
        for folder in app_folders():
            print(f"Claude app: added to {add_to_app(folder)}. Quit the app completely and open it again.")
            done += 1
    if "claude-code" in targets:
        claude = shutil.which("claude")
        if claude:
            add_to_code(claude)
            print("Claude Code: added for your user. Start a new session.")
            done += 1
    if not done:
        print("Neither the Claude app nor Claude Code found. For other MCP clients add:\n"
              + json.dumps({"mcpServers": {NAME: server_entry()}}, indent=2))
        return 1
    print("Now check LabVIEW with: vi-scripter doctor")
    return 0
