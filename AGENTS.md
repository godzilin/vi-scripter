# Rules for AI agents using vi-scripter

## Safety
- Work on a copy. The only undo is `revert`. Never `save` over the user's VI unasked.
- `run` executes real code: ask first if it may drive hardware, write files or use the network.
- "no answer from the agent" means a dialog is open in LabVIEW: ask the user, do not retry.

## Spend few tokens
- Build with one `batch` (or one MCP call). It stops at the first failure.
- Wire and create by name: no listing needed. Place objects 80+ px apart.
- `add`, `copy`, `subvi`, `create` and `comment` print the new `#id`. Keep it.
- List only what you need: `terms VI x`, `terms VI free`. Use `objects VI all` rarely.
- Verify with `state` or `check`. `image` costs most: once, at the end.

## Addressing
- Terminals (`wire`, `create`): `x*y` (name), `x@600,100` (closest to that point),
  `@600,400` (unnamed, e.g. a constant) or `#id`. Direction is implied. Case sensitive.
- Objects (`move delete into value rename copy connect`): `#id`.
- `terms` prints `#id in|out wire x,y name`; same `wN` = connected, `-` = free. `delete VI #N` removes wire `wN`.
- `DIAG` is the n-th `*Diagram` row of `objects`; 0 = top level. Positions are diagram coordinates.

## Order
1. Unknown VI: `describe`, then `objects` / `terms`.
2. `new`, `add` / `subvi` / `copy` / `into`, `create`, `wire`.
3. `state` must be `ok`; if not, `check`. Many unwired inputs are optional (`error in`); a While
   loop needs its stop terminal.
4. `set`, `run`, `get`. Arrays: `set VI name '[1,2,3]'`.
5. `cleanup`, `comment`, `document`, `save`, `quit`.

## Extras
- SubVI pins: `connect VI #id N`. Left (inputs) 11 10 9 8, right (outputs) 3 2 1 0, top to bottom;
  8 = error in, 0 = error out.
- The user wants to watch: `show` first, `hide` after. Default is headless.

## Gotchas
- Full Windows paths, quoted with `'...'`.
- `rename` last: `set` / `get` keep needing the old name.
- Two VIs with the same file name cannot be loaded at once.
- Do not open the target through a `.lvproj`.
- Missing function? `copy` it from any VI that has it.

## Example
```sh
vi-scripter batch - <<'EOF'
new 'C:\work\mul.vi'
add 'C:\work\mul.vi' multiply 300 200
create control 'C:\work\mul.vi' x
create control 'C:\work\mul.vi' y
create indicator 'C:\work\mul.vi' 'x*y'
set 'C:\work\mul.vi' x 3
set 'C:\work\mul.vi' y 4
run 'C:\work\mul.vi'
get 'C:\work\mul.vi' 'x*y'
save 'C:\work\mul.vi'
EOF
```
PowerShell: put the lines in a file and run `vi-scripter batch steps.txt`.
