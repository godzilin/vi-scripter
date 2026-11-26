# vi-scripter

Build, edit and run block diagrams from the command line, for use with LabVIEW™ software.
Made for AI agents and scripts.

```sh
vi-scripter new 'C:\work\demo.vi'
vi-scripter add 'C:\work\demo.vi' multiply 300 200
vi-scripter create control 'C:\work\demo.vi' x
```

## Let your AI agent install it
Paste this into an agent that can run commands (Claude Code, or the Code tab of the Claude app):

> Install vi-scripter from https://github.com/godzilin/vi-scripter following "Steps for the agent" in its README.

### Steps for the agent
1. Find the installed LabVIEW version (the year).
2. From the latest [release](https://github.com/godzilin/vi-scripter/releases/latest), take the zip
   ending in `-labview<year>.zip` and run `python -m pip install <zip URL>`.
3. If LabVIEW is in a VM or another machine, configure it (see below) and run `vi-scripter setup`.
4. Run `vi-scripter install` (adds the MCP server to the Claude app and Claude Code).
5. Run `vi-scripter doctor`. If it fails, check that VI Scripting is enabled in LabVIEW.
6. Tell the user to restart the Claude app or start a new session.

By hand it is the same: `pip install .`, `vi-scripter install`. Without MCP, give the agent
[AGENTS.md](AGENTS.md). The plain chat of the app and claude.ai cannot run the installation.

## What it does
- Read objects, terminals and wires.
- Create, wire, move and delete: controls, constants, indicators, SubVIs, 60+ functions, loops.
- Stable object ids and compact output, to spend few tokens.
- Set the connector pane and use the VI as a SubVI.
- Add comments on the diagram.
- Save, revert, run, set inputs and read outputs (arrays and clusters included).
- Export the diagram and panel as PNG, and describe a VI as text.

`vi-scripter --help` lists every command.

## Requirements
- LabVIEW™ software on Windows (VIs available for 2017 to 2026), with VI Scripting enabled
  (*Tools > Options > VI Server > Show VI Scripting functions*).
- Python 3.8 or newer.

## Install
Download the zip that matches your LabVIEW version from
[Releases](https://github.com/godzilin/vi-scripter/releases), unzip it, and inside the folder run:
```sh
pip install .
```
`git clone` gives you the 2026 VIs only.

Only 2026 has been tested on its own LabVIEW. The 2017-2025 VIs were exported with
*Save for Previous* and checked in 2026, so please report problems.

### LabVIEW on this computer (Windows)
Nothing to configure. Check it with:
```sh
vi-scripter doctor
```

### LabVIEW in a Windows VM or another machine
Both sides must see one shared folder.

```sh
vi-scripter config dir=/path/to/share/vi-scripter 'guest_dir=Z:\vi-scripter'
vi-scripter setup
```
Then start the agent on Windows, with the user logged in:
```bat
powershell -ExecutionPolicy Bypass -File Z:\vi-scripter\agent.ps1
```
For libvirt VMs it can start by itself:
```sh
vi-scripter config "start=python3 $PWD/contrib/libvirt_start.py VM_NAME WINDOWS_USER"
```
Paths given to commands are always **as Windows sees them**.

## Watch it work
Headless by default. `vi-scripter show` opens each block diagram as it is edited and highlights the
changes; `vi-scripter hide` goes back. With an AI agent, just ask to watch.

## When you are done
`vi-scripter quit` closes the hidden LabVIEW the tool started. It also closes after 5 idle minutes,
unless there are unsaved changes or visible windows.

## Security
Anyone who can write in the working folder can edit and **run** code as the Windows user.
Do not share that folder with people you do not trust.

## Limits
- Undo is only `revert` (back to the last save). Work on copies.
- Functions come from a fixed set (see `vi-scripter --help`); `copy` reuses anything from another VI.
- Case structures: cannot add or switch cases. No `replace`.
- After `rename`, `set` and `get` still need the old name.
- `show` presses Ctrl+E on the VI window to open its diagram: do not type while it opens.
- Linux or macOS LabVIEW is not supported (it has no COM).

## Tests
```sh
python -m unittest discover tests   # no LabVIEW needed
python tests/e2e.py                 # against your LabVIEW
```

## License
Free to use, modify and share for **noncommercial** purposes, keeping the credit:
[PolyForm Noncommercial 1.0.0](LICENSE). Commercial redistribution is prohibited.

LabVIEW™ is a trademark of National Instruments. Neither godzilin, nor any software programs or
other goods or services offered by godzilin, are affiliated with, endorsed by, or sponsored by
National Instruments.

Copyright © 2026 National Instruments Corporation. All Rights Reserved.
(Notice required by NI for applications built with its software; it covers NI's software, not this code.)
