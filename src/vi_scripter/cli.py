"""Command line client. It talks to agent.ps1 through request files in a folder both sides see."""
import json
import ntpath
import os
import shlex
import shutil
import signal
import subprocess
import sys
import textwrap
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent

# name: (min args, max args, positions of file paths, usage, help)
OPS = {
    "new": (1, 1, (0,), "VI", "create an empty VI"),
    "objects": (1, 2, (0,), "VI [all]", "#id, class, x,y (all: also terminals and wires)"),
    "terms": (1, 2, (0,), "VI [free|NAME]", "#id, in|out, wire, x,y, name of terminals"),
    "move": (4, 4, (0,), "VI IDX LEFT TOP", "move an object"),
    "delete": (2, 2, (0,), "VI IDX", "delete an object or a wire"),
    "cleanup": (1, 1, (0,), "VI", "Clean Up Diagram"),
    "wire": (3, 3, (0,), "VI SRC SINK", "wire two terminals (see TERM)"),
    "create": (3, 3, (1,), "control|constant|indicator VI TERM", "create wired to a terminal (see TERM)"),
    "subvi": (4, 4, (0, 1), "VI SUBVI LEFT TOP", "drop a SubVI"),
    "add": (4, 5, (0,), "VI PIECE LEFT TOP [DIAG]", "drop a primitive, constant or structure"),
    "copy": (5, 6, (0, 2), "SOURCE IDX VI LEFT TOP [DIAG]", "duplicate any object from another VI"),
    "into": (5, 5, (0,), "VI IDX DIAG LEFT TOP", "move an object into a diagram"),
    "connect": (3, 3, (0,), "VI IDX N", "put a control or indicator on connector pane terminal N"),
    "comment": (4, 5, (0,), "VI TEXT LEFT TOP [DIAG]", "free text comment on the diagram"),
    "value": (3, 3, (0,), "VI IDX VALUE", "set a numeric, string or boolean constant"),
    "rename": (3, 3, (0,), "VI IDX NAME", "change the label of a control or indicator"),
    "open": (1, 1, (0,), "VI", "open the front panel"),
    "close": (1, 1, (0,), "VI", "close the panel; unsaved changes stay in memory"),
    "save": (1, 1, (0,), "VI", "save to disk"),
    "state": (1, 1, (0,), "VI", "ok, broken or running"),
    "set": (3, 3, (0,), "VI CONTROL VALUE", "set a front panel control"),
    "get": (2, 2, (0,), "VI CONTROL", "read a front panel control or indicator"),
    "run": (1, 2, (0,), "VI [SECONDS]", "run the VI, abort after SECONDS (default 30)"),
    "image": (1, 2, (0,), "VI [diagram|panel]", "export PNG images, print their paths"),
    "describe": (1, 1, (0,), "VI", "description, controls, indicators, data types, SubVIs"),
    "document": (2, 2, (0,), "VI TEXT", "write the VI description (shown in context help)"),
    "check": (1, 1, (0,), "VI", "why is it broken: loose wires and unwired inputs"),
    "revert": (1, 1, (0,), "VI", "drop unsaved changes"),
    "show": (0, 1, (0,), "[VI]", "visible mode: watch the diagram being built"),
    "hide": (0, 0, (), "", "back to headless (default)"),
    "quit": (0, 1, (), "[force]", "close the hidden LabVIEW (keeps unsaved work unless force)"),
    "doctor": (0, 0, (), "", "check LabVIEW and the scripting VIs"),
}
PIECES = (
    "add subtract multiply divide increment greater less equal and not select index-array "
    "build-array array-size wait concat number string boolean bundle unbundle while for case "
    "decrement abs sqrt negate round quotient or xor not-equal greater-equal less-equal "
    "equal-zero random tick-count string-length string-subset search-replace match-pattern "
    "number-to-string string-to-number format-fraction format-string scan-string "
    "replace-subset array-insert array-delete array-init array-search array-sort "
    "array-reverse array-sum merge-errors dialog build-path to-double to-int32 "
).split()


class UsageError(Exception):
    pass


def brief_usage():
    """Command signatures only, to spend few tokens in an AI agent's context."""
    lines = [f"{name} {args}".rstrip() for name, (_, _, _, args, _) in OPS.items()]
    return "\n".join(lines + [
        "IDX: #id from objects. SRC/SINK/TERM: name, name@X,Y or #id from terms.",
        "DIAG: n-th *Diagram in objects, 0 = top.",
        "PIECE: " + " ".join(PIECES),
    ])


def usage():
    lines = ["usage: vi-scripter COMMAND [ARGS]", ""]
    lines += [f"  {name + ' ' + args:<42}{text}" for name, (_, _, _, args, text) in OPS.items()]
    lines += [
        "",
        f"  {'batch FILE|-':<42}one command per line, stop at the first failure",
        f"  {'config [dir=.. guest_dir=.. start=..]':<42}show or change the configuration",
        f"  {'setup':<42}copy the agent and VIs to the working folder",
        f"  {'install [claude-app] [claude-code]':<42}register the MCP server in your Claude apps",
        f"  {'mcp':<42}run as an MCP server (stdio) for AI agents",
        f"  {'restart | stop':<42}restart or stop the agent (stop also closes a hidden LabVIEW)",
        "",
        "IDX is an #id (or index) from objects.",
        "SRC, SINK, TERM: a terminal name, name@LEFT,TOP (closest match), or #id from terms.",
        "DIAG is the n-th *Diagram object in objects (0 = top level).",
        *textwrap.wrap("PIECE: " + " ".join(PIECES), 96, break_on_hyphens=False),
    ]
    return "\n".join(lines)


def config_path(env=os.environ):
    if os.name == "nt":
        base = Path(env.get("APPDATA", Path.home()))
    else:
        base = Path(env.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "vi-scripter" / "config.json"


def read_config_file(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except ValueError as error:
        raise UsageError(f"invalid JSON in {path}: {error}")


def load_config(env=os.environ, windows=os.name == "nt"):
    data = read_config_file(config_path(env))
    for key in ("dir", "guest_dir", "start"):
        value = env.get("VI_SCRIPTER_" + key.upper())
        if value:
            data[key] = value
    if isinstance(data.get("start"), str):
        data["start"] = shlex.split(data["start"], posix=not windows)
    if not data.get("dir") and windows:
        data["dir"] = str(Path(env.get("LOCALAPPDATA", Path.home())) / "vi-scripter")
    if not data.get("dir") or not (windows or data.get("guest_dir")):
        raise UsageError(
            "LabVIEW runs on another machine: set dir (shared folder, as seen here) and guest_dir\n"
            "(the same folder, as seen by Windows):\n"
            "  vi-scripter config dir=/path/to/share/vi-scripter 'guest_dir=Z:\\vi-scripter'")
    data["dir"] = Path(data["dir"]).expanduser()
    return data


def parse_batch(text):
    ops = []
    for line in text.splitlines():
        lex = shlex.shlex(line, posix=True)
        lex.whitespace_split = True
        lex.escape = ""  # backslashes belong to Windows paths
        words = list(lex)
        if words:
            ops.append(words)
    return ops


def prepare(op, local):
    """Validate one command and make its file paths valid for the machine that runs LabVIEW."""
    name, args = op[0], list(op[1:])
    if name not in OPS:
        raise UsageError(f"unknown command: {name}\n\n{usage()}")
    low, high, paths, signature, _ = OPS[name]
    if not low <= len(args) <= high:
        raise UsageError(f"usage: vi-scripter {name} {signature}")
    if any(c in a for a in args for c in "\t\r\n"):
        raise UsageError("arguments cannot contain tabs or newlines")
    for i in paths:
        if local:
            args[i] = os.path.abspath(args[i])
        elif not (ntpath.splitdrive(args[i])[0] and ntpath.isabs(args[i])):
            raise UsageError(f"give the full path as Windows sees it (C:\\...\\x.vi), not: {args[i]}")
    return [name] + args


def deploy(config):
    target = config["dir"]
    (target / "vi").mkdir(parents=True, exist_ok=True)
    (target / "rpc").mkdir(exist_ok=True)
    shutil.copyfile(PACKAGE / "agent.ps1", target / "agent.ps1")
    for source in (PACKAGE / "vi").glob("*.vi"):
        shutil.copyfile(source, target / "vi" / source.name)


def start_agent(config):
    guest = config.get("guest_dir")
    if not guest:
        flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-File", str(config["dir"] / "agent.ps1")],
            creationflags=flags, cwd=str(config["dir"]), stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    elif config.get("start"):
        subprocess.run(config["start"] + [guest], check=True, stdout=subprocess.DEVNULL)
    else:
        print("start the agent on the Windows machine:\n  powershell -ExecutionPolicy Bypass "
              f"-File {ntpath.join(guest, 'agent.ps1')}", file=sys.stderr)


def wait(condition, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.05)
    return False


def post(rpc, text):
    tmp = rpc / "req.tmp"
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(rpc / "req.txt")
    return lambda: not (rpc / "req.txt").exists()


def stop_agent(config):
    rpc = config["dir"] / "rpc"
    if not wait(post(rpc, "quit\n"), 2):
        (rpc / "req.txt").unlink()
        return False
    time.sleep(0.5)
    return True


def call(config, ops, out=sys.stdout):
    rpc = config["dir"] / "rpc"
    ident = uuid.uuid4().hex
    text = "\n".join([ident] + ["\t".join(op) for op in ops]) + "\n"
    consumed = post(rpc, text)
    if not wait(consumed, 3):
        start_agent(config)
        if not wait(consumed, 30):
            (rpc / "req.txt").unlink()
            raise UsageError("the agent did not pick up the request: is Windows logged in "
                             "and the folder reachable from both sides?")

    lines = []

    def answered():
        try:
            lines[:] = (rpc / "res.txt").read_text(encoding="utf-8").splitlines()
        except OSError:
            return False
        return bool(lines) and lines[-1].endswith(ident)

    limit = sum(60 + int(op[2]) if op[0] == "run" and len(op) > 2 else 60 for op in ops)
    if not wait(answered, 60 + limit):
        raise UsageError("no answer from the agent (is a dialog open in LabVIEW?)")
    for line in lines[:-1]:
        if line.startswith("@out/"):
            line = str(config["dir"].joinpath(*line[1:].split("/")))
        print(line, file=out)
    return 0 if lines[-1].split()[1] == "ok" else 1


@contextmanager
def locked(folder):
    """One request at a time."""
    with open(folder / "lock", "a+") as handle:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            while True:
                try:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    time.sleep(0.1)
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX)
            yield


def configure(pairs):
    path = config_path()
    data = read_config_file(path)
    for pair in pairs:
        key, sep, value = pair.partition("=")
        if not sep or key not in ("dir", "guest_dir", "start"):
            raise UsageError("usage: vi-scripter config [dir=PATH] [guest_dir=PATH] [start=COMMAND]")
        if value:
            data[key] = value
        else:
            data.pop(key, None)
    if pairs:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(f"{path}\n{json.dumps(data, indent=2)}")
    return 0


def main(argv):
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(usage())
        return 0 if argv else 2
    if argv[0] == "config":
        return configure(argv[1:])
    if argv[0] == "install":
        from . import install
        return install.install(argv[1:] or install.TARGETS)
    if argv[0] == "mcp":
        from . import mcp
        return mcp.serve()
    config = load_config()
    local = not config.get("guest_dir")
    command = argv[0]
    if command == "batch":
        if len(argv) != 2:
            raise UsageError("usage: vi-scripter batch FILE|-")
        text = sys.stdin.read() if argv[1] == "-" else Path(argv[1]).read_text(encoding="utf-8")
        ops = [prepare(op, local) for op in parse_batch(text)]
    elif command not in ("setup", "restart", "stop"):
        ops = [prepare(argv, local)]

    if command == "setup" or command in ("restart", "stop"):
        prepare_folder(config, command)
        with locked(config["dir"] / "rpc"):
            stop_agent(config)
            if command == "setup":
                deploy(config)
                print(f"deployed to {config['dir']}")
            elif command == "restart":
                start_agent(config)
        return 0
    return execute(config, ops)


def prepare_folder(config, command=None):
    """Make sure the working folder exists; deploy to it the first time on a local LabVIEW."""
    if command != "setup" and not (config["dir"] / "agent.ps1").exists():
        if config.get("guest_dir"):
            raise UsageError(f"nothing in {config['dir']} yet: run vi-scripter setup")
        deploy(config)
    config["dir"].mkdir(parents=True, exist_ok=True)
    (config["dir"] / "rpc").mkdir(exist_ok=True)


def execute(config, ops, out=sys.stdout):
    prepare_folder(config)
    with locked(config["dir"] / "rpc"):
        return call(config, ops, out)


def run():
    if hasattr(signal, "SIGPIPE"):
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    sys.stdout.reconfigure(errors="replace")
    try:
        sys.exit(main(sys.argv[1:]))
    except (UsageError, OSError, subprocess.CalledProcessError, ValueError) as error:
        print(error, file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    run()
