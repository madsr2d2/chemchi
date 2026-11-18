# Domain Docs

How the engineering skills should consume this repo's domain documentation when exploring the codebase.

## Before exploring, read these

- **`GLOSSARY.md`** at the repo root, or
- **`GLOSSARY-MAP.md`** at the repo root if it exists: it points at one `GLOSSARY.md` per context. Read each one relevant to the topic.
- **`docs/adr/`**: read ADRs that touch the area you're about to work in. In multi-context repos, also check `src/<context>/docs/adr/` for context-scoped decisions.

If any of these files don't exist, **proceed silently**. Don't flag their absence; don't suggest creating them upfront. The `/domain-modeling` skill (reached via `/grill-with-docs` and `/improve-codebase-architecture`) creates them lazily when terms or decisions actually get resolved.

## File structure

Single-context repo (most repos):

```
/
├── GLOSSARY.md
├── docs/adr/
│   ├── 0001-first-decision.md
│   └── 0002-second-decision.md
└── src/
```

Multi-context repo (presence of `GLOSSARY-MAP.md` at the root):

```
/
├── GLOSSARY-MAP.md
├── docs/adr/                          ← system-wide decisions
└── src/
    ├── ordering/
    │   ├── GLOSSARY.md
    │   └── docs/adr/                  ← context-specific decisions
    └── billing/
        ├── GLOSSARY.md
        └── docs/adr/
```

## Use the glossary's vocabulary

When your output names a domain concept (in an issue title, a refactor proposal, a hypothesis, a test name), use the term as defined in `GLOSSARY.md`. Don't drift to synonyms the glossary explicitly avoids.

If the concept you need isn't in the glossary yet, that's a signal: either you're inventing language the project doesn't use (reconsider) or there's a real gap (note it for `/domain-modeling`).

## Number ADRs

Give a new decision record the next unused number: a zero-padded four-digit prefix on the filename, before the slug (`0007-some-decision.md`), so numbering stays ordered by acceptance. Numbers are unique but need not be consecutive — retiring an ADR never forces a renumbering cascade — so `docs/adr/` may carry gaps. The repository's hygiene check (`test_adr_citations_and_numbers_are_sound`) keeps numbers unique and fails on a duplicate prefix, or on a citation that does not resolve to exactly one record. It reads the hyphen form (`ADR-0005`), the space form (`ADR 0005`), the run-together form (`ADR0005`), lists (`ADRs 0012, 0013 and 0014`) and a citation wrapped over a line break in Markdown, and it scans every file under `src/`, `tests/`, `tools/` and `docs/` (but not `docs/plans/`), besides `README.md`, `CONTRIBUTING.md`, `CLAUDE.md` and `GLOSSARY.md`.

## Flag ADR conflicts

If your output contradicts an existing ADR, surface it explicitly rather than silently overriding:

> _Contradicts ADR 0007 (the barrier workflow deletes its temporary one-step IRC), but worth reopening because…_
