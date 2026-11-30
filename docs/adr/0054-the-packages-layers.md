# The package has layers, and an import goes down one

The package's modules sit in layers, and `tests/test_layers.py` reads every
module's imports, inside functions too, and fails on one that crosses a layer
the wrong way or closes a cycle.

From the bottom: the root package `chemchi` (its `__init__` imports nothing of
the package); the core (`chemchi.core`) and the build tier (`chemchi.build`),
which may import each other but form no module cycle; the shared front-end
package (`chemchi.shared`); the command tier (`chemchi.cli`) and the TUI
(`chemchi.tui`) beside each other; `chemchi.__main__` and `chemchi.validate` on
top. The TUI imports nothing from the command tier. The one edge between the
two front ends is `chemchi.cli.commands.tui`, which imports `chemchi.tui.app`
because it is the command that starts the TUI.

`chemchi.shared` holds what both front ends need and is terminal-free: the
geometry renderer (`geometry_text`, which `snapshot` and the TUI both draw
with) and the stale-skill check (`skillcheck`: the check, its warning lines, its
once-a-day cache and the comparison with the shipped files).

The stale-skill check compares an installed copy with the files this chemchi
ships, and one of them, `reference.md`, is rendered from the argparse parser
that `cli` builds from every command module. Putting the parser in `shared`
would make the shared tier import every command, so the check takes the shipped
files as an argument. `chemchi tui` renders them from the parser it was parsed
by and hands them to `MonitorApp`; an app built without them shows no
stale-skill line. For the same reason a command that needs the whole parser
(`skill`, and `tui` for those files) reads it off its own arguments, where
`cli.commands.build_parser` set it as a default, and does not import the module
that builds it: that import would close a cycle through the command registry.

The core has no import cycle, lazy imports counted; the layer test allows none
anywhere in the package. Measured before it was broken, twenty-nine core modules
formed one strongly connected component through 106 edges, every closing edge an
import inside a function. What broke it, bottom to top: the per-program log
readers (`crestlog`, `xtblog`) sit below `dispatch`, the one module that chooses a
parser; status sits below the job; the TOML reader sits below the job kinds; the
exploration's typed document base (`explore_document`) sits below the
records and below the Candidates and set modules that define their own, and the
pinned docking poses (`pool`) sit below `paths`, which reads them; and what
decides which Candidates and scans a plan keeps (`kept_sets`) is part of the
records (`explore_records`), with the pool readers (`explore_pools`) above
them and the Coordinate grid planning in `explore_grid`.
