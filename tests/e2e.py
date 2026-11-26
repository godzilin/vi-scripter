"""End to end test against a real LabVIEW. Builds a VI from nothing, runs it and checks the result.

    python tests/e2e.py
"""
import ntpath
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from vi_scripter import cli  # noqa: E402

config = cli.load_config()
run_id = "e2e_" + uuid.uuid4().hex[:8]
local_folder = config["dir"] / run_id
folder = ntpath.join(config.get("guest_dir") or str(config["dir"]), run_id)
main_vi = ntpath.join(folder, f"{run_id}.vi")
sub_vi = ntpath.join(folder, f"{run_id}_sub.vi")
array_vi = ntpath.join(folder, f"{run_id}_array.vi")
pieces_vi = ntpath.join(folder, f"{run_id}_pieces.vi")
adder_vi = ntpath.join(folder, f"{run_id}_adder.vi")
user_vi = ntpath.join(folder, f"{run_id}_user.vi")
check_vi = ntpath.join(folder, f"{run_id}_check.vi")


def lv(*args, fails=False):
    done = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv.pop(1)); "
                           "from vi_scripter.cli import run; run()", sys.path[0], *map(str, args)],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    if (done.returncode != 0) != fails:
        raise AssertionError(f"vi-scripter {' '.join(map(str, args))} -> {done.returncode}\n"
                             f"{done.stdout}{done.stderr}")
    return done.stdout.strip()


def rows(command, vi):
    """Listings as [ref, kind, x, y, way, wire, name]; every object, terminals and wires included."""
    result = []
    for line in lv(command, vi, *(["all"] if command == "objects" else [])).splitlines():
        f = line.split("\t")
        if command == "objects":
            result.append([f[0], f[1], *f[2].split(","), "", "", ""])
        else:
            result.append([f[0], "", *f[3].split(","), f[1], f[2], f[4] if len(f) > 4 else ""])
    return result


def index(command, vi, **want):
    columns = {"kind": 1, "x": 2, "y": 3, "way": 4, "wire": 5, "name": 6}
    for row in rows(command, vi):
        if all(row[columns[k]] == str(v) for k, v in want.items()):
            return row[0]
    raise AssertionError(f"no {command} row with {want}")


def refs(vi, kind):
    return [r[0] for r in rows("objects", vi) if r[1] == kind]


def check():
    lv("doctor")
    lv("new", main_vi)
    lv("new", main_vi, fails=True)

    lv("add", main_vi, "multiply", 300, 200)
    lv("create", "control", main_vi, "x")
    lv("create", "control", main_vi, "y")
    lv("create", "indicator", main_vi, "x*y")
    lv("create", "control", main_vi, "x", fails=True)
    lv("create", "control", main_vi, "nope", fails=True)
    assert lv("state", main_vi) == "ok"
    lv("set", main_vi, "x", 3)
    lv("set", main_vi, "y", 4)
    lv("run", main_vi)
    assert lv("get", main_vi, "x*y") == "12"

    lv("wire", main_vi, "x", "y", fails=True)
    lv("delete", main_vi, 0, fails=True)
    lv("move", main_vi, 999, 0, 0, fails=True)
    wires = len([r for r in rows("objects", main_vi) if r[1] == "Wire"])
    lv("delete", main_vi, index("objects", main_vi, kind="Wire"))
    assert len([r for r in rows("objects", main_vi) if r[1] == "Wire"]) == wires - 1

    lv("add", main_vi, "add", 600, 100)
    lv("wire", main_vi, "x*y", "x@600,100")
    lv("add", main_vi, "number", 600, 400)
    lv("wire", main_vi, "@600,400", "y@600,100")
    lv("add", main_vi, "number", 100, 400)
    lv("value", main_vi, index("objects", main_vi, kind="DigitalNumericConstant"), 2.5)
    lv("add", main_vi, "while", 100, 500)
    lv("into", main_vi, index("objects", main_vi, kind="DigitalNumericConstant"), 1, 150, 550)
    lv("add", main_vi, "increment", 200, 550, 1)

    lv("new", sub_vi)
    lv("subvi", main_vi, sub_vi, 500, 200)
    lv("copy", main_vi, index("objects", main_vi, kind="SubVI"), main_vi, 500, 300)
    control = index("objects", main_vi, kind="ControlTerminal")
    lv("move", main_vi, control, 50, 50)
    lv("rename", main_vi, control, "Renamed")
    assert any(row[6] == "Renamed" for row in rows("terms", main_vi))

    lv("cleanup", main_vi)
    lv("comment", main_vi, "Multiplies the two inputs", 300, 60)
    assert any(r[1:4] == ["Text", "300", "60"] for r in rows("objects", main_vi))
    lv("save", main_vi)

    # ids survive edits that shift the indices
    made = lv("add", main_vi, "increment", 1300, 100)
    uid = made
    assert uid.startswith("#"), made
    lv("add", main_vi, "decrement", 1300, 300)
    lv("move", main_vi, uid, 1300, 200)
    assert any(r[1:4] == ["Function", "1300", "200"] and r[0] == uid for r in rows("objects", main_vi))
    lv("create", "control", main_vi, index("terms", main_vi, x=1300, y=200, way="in"))
    lv("delete", main_vi, uid)
    assert not any(r[0] == uid for r in rows("objects", main_vi))
    lv("delete", main_vi, uid, fails=True)
    lv("save", main_vi)

    lv("show", main_vi)
    lv("add", main_vi, "divide", 1100, 100)
    lv("hide")

    # wires through a structure
    lv("add", main_vi, "while", 900, 600)
    lv("add", main_vi, "increment", 980, 680, 2)
    lv("add", main_vi, "number", 800, 680)
    lv("wire", main_vi, "@800,680", "x@980,680")

    lv("revert", main_vi)
    assert not any(r[1:4] == ["WhileLoop", "900", "600"] for r in rows("objects", main_vi))

    for what in ("diagram", "panel"):
        for path in lv("image", main_vi, what).splitlines():
            assert Path(path).read_bytes()[:4] == b"\x89PNG", path

    lv("new", array_vi)
    lv("add", array_vi, "array-size", 300, 200)
    lv("add", array_vi, "index-array", 300, 300)
    lv("create", "control", array_vi, "array@300,200")
    name = [r[6] for r in rows("terms", array_vi) if r[0] in refs(array_vi, "ControlTerminal")][0]
    assert all("\t-\t" in line for line in lv("terms", array_vi, "free").splitlines())
    assert len(lv("objects", array_vi).splitlines()) < len(rows("objects", array_vi))
    lv("set", array_vi, name, "[1, 2.5, 3]")
    assert lv("get", array_vi, name).replace(".0", "") == "[1,2.5,3]"
    lv("set", array_vi, name, "7", fails=True)
    lv("document", array_vi, "Checks arrays.")
    assert "description\tChecks arrays." in lv("describe", array_vi)
    described = lv("describe", array_vi)
    assert f"control\t1\t{name}\t" in described and "array" in described, described


def sub_vi_with_pane():
    """A VI built from nothing, given a connector pane and used as a SubVI."""
    lv("new", adder_vi)
    lv("add", adder_vi, "add", 300, 200)
    lv("create", "control", adder_vi, "x")
    lv("create", "control", adder_vi, "y")
    lv("create", "indicator", adder_vi, "x+y")
    ids = refs(adder_vi, "ControlTerminal")
    for uid, slot in zip(ids, (11, 8, 3)):
        lv("connect", adder_vi, uid, slot)
    lv("save", adder_vi)
    lv("new", user_vi)
    lv("subvi", user_vi, adder_vi, 300, 300)
    lv("create", "control", user_vi, "x")
    lv("create", "control", user_vi, "y")
    lv("create", "indicator", user_vi, "x+y")
    lv("set", user_vi, "x", 40)
    lv("set", user_vi, "y", 2)
    lv("run", user_vi)
    assert lv("get", user_vi, "x+y") == "42"


def diagnosis():
    lv("new", check_vi)
    lv("add", check_vi, "add", 300, 200)
    lv("create", "control", check_vi, "x")
    report = lv("check", check_vi)
    assert report.startswith("state\tbroken") and report.endswith(" y") and "bad wires" not in report, report
    lv("create", "control", check_vi, "y")
    assert lv("check", check_vi) == "state\tok"
    lv("add", check_vi, "while", 500, 100)
    report = lv("check", check_vi)
    lines = report.splitlines()
    assert lines[0] == "state\tbroken" and len(lines) == 2, report


def every_piece():
    """Each name that add accepts must produce an object."""
    lv("new", pieces_vi)
    batch = local_folder / "pieces.txt"
    batch.write_text("".join(
        f"add '{pieces_vi}' {name} {100 + 160 * (i % 8)} {100 + 200 * (i // 8)}\n"
        for i, name in enumerate(cli.PIECES)), encoding="utf-8")
    assert lv("batch", batch).count("#") == len(cli.PIECES)


try:
    check()
    sub_vi_with_pane()
    diagnosis()
    every_piece()
    print("all ok")
finally:
    for vi in (main_vi, sub_vi, array_vi, pieces_vi, adder_vi, user_vi, check_vi):
        for command in ("revert", "close"):
            try:
                lv(command, vi)
            except AssertionError:
                pass
    shutil.rmtree(local_folder, ignore_errors=True)
