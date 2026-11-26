# Roadmap

Ordered by value for effort.

## 0.2 - see and verify (no VI changes, works on every LabVIEW version)
- [x] Fix: wiring into or out of a structure reported a failure.
- [x] `image`: PNG of the block diagram or front panel.
- [x] `describe`: description, controls and indicators with data types, SubVIs.
- [x] `revert`: drop unsaved changes.
- [x] `get` / `set` for arrays and clusters (JSON).
- [ ] Continuous integration for the offline tests.

## 0.3 - easier to drive
- [x] Stable object ids (`#id`), so indices do not need to be listed again.
- [x] 37 more functions in `add`.
- [x] `quit`: no more hidden LabVIEW left running.
- [x] `show` / `hide`: watch the diagram being built, or work headless.

## 0.4 - new capabilities
- [x] MCP server.
- [x] Connector pane, so a created VI can be used as a SubVI.
- [x] Free text comments and VI description.
- [x] `check`: why a VI is broken.

## 0.5 - fewer tokens
- [x] Compact `objects`, `terms` and `check`; filters for `terms`.
- [x] Short acknowledgements, shorter MCP definition and agent rules.

## 0.6
- [ ] `terms` shows the owner of each terminal; `objects` shows names and constant values.
- [ ] `rename`: `set` and `get` still need the old name.
- [ ] `replace`.
- [ ] Case structures: add and switch cases. Shift registers, sequence and event structures.
- [ ] Continuous integration for the offline tests.

## To investigate
- Why a VI is broken (error list).
- Dropping any primitive by name.

## Not planned
Native Linux or macOS LabVIEW (no COM). Projects and builds.
