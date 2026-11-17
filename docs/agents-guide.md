# Agents and the shipped skill

Part of the chemchi manual; the front door is [README.md](../README.md).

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
