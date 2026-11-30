# Agents and the shipped skill

Part of the chemchi manual; the front door is [README.md](../README.md).

## How a person, an agent and chemchi divide the work

chemchi is built around a clean split: **deterministic tools own the combinatorial and numerical inner loops; the person and their agent own chemical framing, multi-step strategy, troubleshooting and interpretation.**

| layer | who owns it | what happens |
|---|---|---|
| **Framing the flask** | Person + agent | Choose the chemical model before jobs run: protonation states, tautomers, counterions, explicit solvent or catalyst molecules, `--atoms` search regions on large substrates, and whether to run a blind `pot propose --enumerate` or a targeted `--mapped` / `--product` check. |
| **1-step exploration** | Deterministic `chemchi pot ts` (`--plan-only` to stop at the plan) | Enumerate feasible bond-change sets, deduplicate to distinct Driver sets, build starts, run coordinate grids, OptTS and IRCs, and apply strict verification gates (one imaginary mode, verified IRC ends, no-change and gas-phase ion-pair rejection). |
| **Multi-step branching** | Person + agent | Avoid the $N^k$ combinatorial explosion of blind network explorers by reading a step's verified intermediates and barriers, filtering out dead ends and GFN2 artifacts, and choosing which productive intermediates (and state changes) to explore next. |
| **Interpretation & blind spots** | Person + agent | Group raw saddles into named mechanistic families, flag semiempirical artifacts, and spot chemistry outside the automated bounds (e.g. concerted three-bond steps or clipped guess margins) that calls for a targeted follow-up. |
| **DFT refinement & recovery** | Agent + `chemchi` guardrails | Promote the competing Seed-set saddles to DFT (`derive`, `--like`, `--inhess`), diagnose and fix ORCA failures (`show`, `conv`, `freqs`, `displace`, `edit`), and assemble consistent free-energy profiles (`barrier`) while the person watches and steers from the shared TUI pane (`view`, `focus`). |

The agent never silently overwrites a job or guesses past an attention flag: every command is bounded, inspectable on disk, and gated by deterministic checks and the person's consents.

## For agents: the shipped skill

```
chemchi skill                        # print SKILL.md (the skill's instructions)
chemchi skill --file NAME            # print another of the skill's files (reference.md, …)
chemchi skill install                # write every file to ~/.claude/skills/chemchi/
chemchi skill install --project .    # or to ./.claude/skills/chemchi/
chemchi skill --check --project .    # 0 current, 1 stale or edited, 2 absent
```

The skill ships inside the package and is released with the commands it
describes: SKILL.md, its topic files and a generated `reference.md`. The
command reference is generated from the argparse parsers each time, so it
cannot list a flag that does not exist. The installed SKILL.md carries
`chemchi_version` in its frontmatter, and `--check` catches an upgrade that
was not followed by a reinstall, or a missing file.

`chemchi` also checks the installed skill by itself, so a stale copy cannot
stay silent: any command other than the TUI warns on stderr when the user
install (`~/.claude/skills/chemchi`) or the nearest project install walking up
from `--root` differs from the running chemchi. The one copy `chemchi skill
install` repairs or `chemchi skill --check` reports is left to that command's
own output; every other differing copy still warns. There is at most one line per
copy, and a copy is named at most once a day for the same line. A version gap
is named as such; a same-version difference is called "edited", because
installing over it would discard the edit. The warning never writes stdout,
never changes an exit code and repairs nothing, and `CHEMCHI_NO_SKILL_CHECK=1`
silences it. The TUI shows the same line on its status line at start instead,
on every start. `--check` remains the detailed, on-demand form.
