# Rules for AI agents using vi-scripter

Follow these to edit LabVIEW VIs quickly and without breaking anything.

## Safety first
1. **Work on a copy.** The only undo is `revert` (back to the last `save`). Never `save` over the user's original without permission.
2. **`run` executes real code.** If the VI may drive hardware, write files or use the network,
   ask the user before running it.
3. Nothing is on disk until `save`. `close` only closes the panel; `revert` is what discards changes.
4. If a command answers "no answer from the agent", a dialog is probably open in LabVIEW.
   Ask the user to look. Do not retry in a loop.

## When you are done
Run `quit`. LabVIEW started by this tool has no window, so the user cannot close it. `quit` refuses
to close it while there are unsaved changes or open windows; save or `revert` first. As a fallback it
closes by itself after 5 idle minutes.

## Headless or visible
Default is **headless**: work until the result is ready, using `image` to check it yourself.
If the user asks to watch, to see the windows or to see how it is built, run `show` first (with the
VI if it exists). The block diagram then opens on their screen and each change is highlighted. It is
slower. Run `hide` to go back. The mode is remembered between commands.

## The model
- `objects VI` prints `index  class  left  top  id` for everything on the block diagram.
- **Use `#id` instead of the index** (`delete VI #57`): ids do not change when you edit, so one
  listing is enough. `add` and `copy` print the id of what they created.
- `terms VI` prints `index  class  left  top  in|out  wire  name  id` for every terminal.
  Terminals with the same `wN` are connected. `-` means unconnected.

## Name terminals, do not number them
`wire` and `create` accept a terminal **name**, so you do not need to call `terms` first:

| Form | Meaning |
|---|---|
| `x*y` | the only terminal with that name and the right direction |
| `x@600,100` | the `x` closest to that point (use the position you gave to `add`) |
| `@600,400` | unnamed terminal closest to that point, e.g. a constant |
| `7` | index from `terms` |

Direction is implied: `wire SRC SINK` looks for an output, then a free input. `create control` and
`create constant` look for a free input, `create indicator` for an output. Names are case sensitive.
An ambiguous name fails and lists the candidates.

## Indices of objects
`move`, `delete`, `into`, `value`, `rename` and `copy` take an index from `objects`.
`objects` and `terms` indices are **different**.

- **Indices change** (ids do not) after `add`, `subvi`, `copy`, `into`, `create`, `wire` and `delete`.
  List again before the next command that takes an index. Names do not change.
- `DIAG` is the n-th object whose class ends in `Diagram` in `objects`. `0` is the top level.
- `LEFT TOP` are diagram coordinates, also for objects inside loops.

## Be fast
1. **Build with one `batch`.** `new`, `add`, `subvi`, `create`, `wire` (by name), `set`, `run`,
   `get`, `state`, `cleanup` and `save` need no index. `batch` stops at the first failure.
2. Give every new object its own position, at least 80 px apart, so `name@LEFT,TOP` is unambiguous.
3. Do all the `add` and `subvi` first, then wire, then `cleanup` once at the end.
4. Only list when you must, and filter: `vi-scripter objects VI | grep -v Wire`.
5. Do not re-check what the command already checks: `move`, `delete`, `wire`, `create` and `add`
   fail with exit code 1 when they have no effect.

## Make a VI usable as a SubVI
`connect VI IDX N` puts a control or indicator (index or `#id` from `objects`) on connector pane
terminal `N` (standard 4-2-2-4 pane):

| Side | Terminals, top to bottom |
|---|---|
| left (inputs) | 11, 10, 9, 8 |
| middle | 7, 6 and 5, 4 |
| right (outputs) | 3, 2, 1, 0 |

By convention 8 is `error in` and 0 is `error out`. Connect, `save`, then `subvi` it into another VI.

## Document the diagram
`comment VI 'text' LEFT TOP` puts a free text label on the diagram (add `DIAG` inside a structure).
Comment the VIs you create, briefly, above the code it explains.

## Look at what you built
- `image VI` writes PNGs of the block diagram and prints their paths. Open them to check layout and
  wiring. `image VI panel` does the front panel. A Case structure gives one image per case.
- `describe VI` lists controls and indicators with data types, and the SubVIs. Start with it on an
  unknown VI.
- `document VI 'text'` writes the VI description. Do it for the VIs you create.
- `revert VI` drops everything since the last `save`.
- Arrays and clusters: `set VI NAME '[1,2,3]'`; `get` prints JSON.
- Wiring from outside a loop to a terminal inside it works and creates the tunnel.

## Order of work
1. `new` a scratch VI, or use a copy of the target.
2. For an existing VI, read it first: `describe`, `image`, then `terms` and `objects`.
3. `add`, `subvi`, `copy`, `into`.
4. `create` controls and indicators, `wire`.
5. `state` must say `ok` before `run`. `broken` is normal while required inputs are unwired.
   If it stays broken, `check VI` lists loose wires (delete them) and unwired inputs (many are
   optional, such as `error in`; a While loop needs its stop terminal wired).
6. `set`, `run`, `get` to check the result.
7. `cleanup`, `save`.

## Example
A VI that multiplies two numbers, in one call:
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
`create` already wires the new object. New controls take the terminal's name.
In PowerShell, put the lines in a file and run `vi-scripter batch steps.txt`.

## Gotchas
- Paths are absolute Windows paths when LabVIEW runs on another machine. Quote them with `'...'`.
- `wire SRC SINK`: source is an output, sink is a free input.
- `value` works only on numeric, string and boolean constants.
- `rename` changes the label, but `set` and `get` keep needing the **old** name. Rename last.
- LabVIEW cannot hold two VIs with the same file name. Use unique names for scratch VIs.
- Do not open the target through a `.lvproj`: you would edit a different copy in memory.
- Missing function? `copy` it from any VI that has it.
