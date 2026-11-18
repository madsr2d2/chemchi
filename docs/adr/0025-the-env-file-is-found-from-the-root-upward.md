# The environment file is found from the root upward

Amends ADR 0005 and ADR 0009.

`chemchi run`, and every command that resolves ORCA, xtb or CREST, reads the nearest `.chemchi.env` at the root or in a directory above it. `--env-file FILE` still overrides, the nearest file wins, and the process environment still wins on a clash. The walk is lexical (`abspath`, not `resolve`), so a message names the path the person gave.

ADR 0005 made the file per-root, and an exploration is run from inside its Reaction folder, so that folder is the root and a project's file above it was never read. A project whose CREST path lives only in that file therefore could not find CREST at `explore --plan` (#332) — the skill told the agent to run from inside the folder, and following it broke the run. Looking upward keeps one project file working for every folder in it, without the skill naming the project root in every command.

Rejected: naming the project root in the skill's commands, because the route's job paths are relative to the Reaction folder, so the root would either break job lookup or force a prefix on every path; a global `--env-file` flag on every command, which is one more thing to forget when the file is project configuration; and resolving symlinks, because a message should name the path the person gave.

A file in a home or a shared parent therefore applies to every project beneath it. The nearest file wins, so a project overrides it, and `--env-file` overrides both.
