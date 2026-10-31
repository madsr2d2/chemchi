# orcamon in its ecosystem

Where orcamon sits among the tools around ORCA and computational chemistry,
what it does that nothing else was found to do, what it should stop trying to
win, and what that implies for development. First written 2026-10-01 against
orcamon 0.1.0; revised 2026-10-02 against `master` at `40e9097`; **revised
2026-10-25** against `master` at `a876080` (still 0.1.0, 863 commits later),
after xtb and CREST runs, the job writers (`new`, `derive`, `dock`, `build`,
`displace`), `barrier`, `sites`, the pair view and the reaction workflow went
in, with a third survey made the same day on reaction and transition-state
exploration and on agents for quantum chemistry. **Revised 2026-10-30**
against `master` at `7c8caf9`, with a fourth survey on the tools that
enumerate or generate reaction mechanisms, made to place the planned
`explore` workflow (ADR 0020, #285, #286) against what exists.

This document is a **development aid**, not marketing. Section 8 says exactly
how far each claim was checked, and section 9 says how to repeat the survey.
Star counts and dates are as of the survey day and will drift.

## 1. Summary

- **orcamon now prepares jobs as well as watching them.** Since the second
  survey it reads xtb and CREST runs beside ORCA's, writes checked jobs
  (`new` from a structure file or a SMILES, `derive` for scans, IRCs,
  NEB-TS, single points and CREST searches, `dock` for ORCA-DOCKER, `build`,
  `displace`), computes `barrier` from ORCA's thermochemistry, and lists a
  job's candidate reacting atoms with `sites`. The skill grew to ten topic
  files; the last, `reaction.md`, takes two partners from a SMILES each to a
  **Seed set** of transition states at GFN2-xTB. The identity from the
  second survey holds, **the place where a person and an agent work on ORCA
  jobs together, with deterministic guardrails**, but the work it covers now
  runs from a SMILES to a seed TS.
- **The reaction workflow puts orcamon in a new field, with real
  competitors.** autodE, TS-tools, FIRECODE, aRST, SCINE Chemoton and
  Schrödinger's AutoTS all find transition states automatically (section
  3.8). Each is an engine a script calls. orcamon is a set of deterministic
  instruments plus a skill: a general agent drives, and the person confirms
  the partners, the pair and the run at gates. It is single-ended (no
  product is guessed; the IRC shows what forms), like Chemoton's NT2 and
  aRST, unlike autodE, TS-tools and AutoTS, which need the product.
  ADR 0020 replaces it with `explore`: bounded enumeration of Bond-change
  sets, a cheap GFN2 product screen, a top-K TS chain and three consent
  points. #285 (two partners) and #286 (one molecule) carry the spec; none of
  it is implemented at `7c8caf9`.
- **The strongest outside evidence for orcamon's bet is a competitor's own
  baseline.** El Agente Quntur (58 agents, Claude Opus 4.5, ORCA 6.0)
  scored 90.5/100 on 17 quantum-chemistry tasks; Claude Code on the same
  model, with generic ORCA skills, scored 61.7. The baseline's failure modes
  were the ones orcamon's commands and gates are built to stop: unconverged
  branches carried forward as if successful, imaginary modes kept,
  inconsistent reference states for barriers, and geometric reasoning
  (section 3.9). orcamon's bet is that a general agent with deterministic
  domain tools closes that gap without a bespoke agent framework. **This is
  untested.**
- **The shared view is still the most distinctive feature**, now with the
  pair view (two partners in one pane, each picked in its own numbering).
  No tool found lets a person and an agent look at the same atoms of a
  running quantum-chemistry job.
- **The guardrails are still the second asset**, and now guard the writers
  too: every draft is checked before it runs and never overwrites, carries
  its Note and Provenance lines, and the reaction workflow gates its TS on
  one imaginary mode that moves the reacting pair.
- **The gaps are evidence and scope.** TS-tools publishes 95% success at
  xtb on mono- and bimolecular reactions and aRST about 97% on reaction
  outcomes; orcamon has one measurement, the pair choice (40/51 hits with
  `sites`, 35/51 without, on DeepSeek Flash), and no end-to-end benchmark.
  The reaction coordinate is one distance, so concerted reactions that move
  several coordinates are outside it (cycloadditions scored 0/6 in the pair
  record). orcamon has one user, and is not on PyPI.
- **Not differentiators:** the molecule viewer (MolTUI), parsing finished
  jobs (OPI, cclib), generic input generation (several MCP servers and
  skills), workflow platforms (DELFIN, El Agente, AiiDA), and now
  high-throughput reaction screening (autodE and TS-tools run lists of
  reactions unattended; orcamon runs one reaction with a person).
- **The strategic bet still fits where the field is heading.** Dral et al.
  expect generalist agents to make specialised agent frameworks
  unnecessary, and Quntur's paper shows how far a generalist agent falls
  short without domain tools. Deterministic tools a generalist agent calls
  are the layer that lasts, and that is the layer orcamon occupies.

## 2. What orcamon is, in one table

Taken from `README.md`, `orcamon --help`, the skill and `docs/adr/` at
`a876080`.

| Aspect | orcamon |
|---|---|
| Input | The live or finished ORCA `.out` (plus the `.inp`), and xtb and CREST logs, read from a directory tree, local or `HOST:PATH` |
| Read commands | `ls`, `show`, `files`, `conv`, `energies`, `geom`, `measure`, `compare`, `select`, `freqs`, `input`, `notes`, `errors`, `tail`, `wait`, `snapshot`, `connectivity`; every command has `--json` (`REPORT_SCHEMA` 7) and meaningful exit codes (0/1/2/4/130) |
| Status model | `not run`, `queued`, `failed`, `finished`, `running`, `quiet`, `stopped`, plus attention flags (`opt_not_converged`, `scan_incomplete`, `irc_not_converged`, `ts_hessian`, `ts_imaginary`, `minimum_imaginary`, `freq_missing`, `qm2_errors`, `hessian_incomplete`, `no_log`), a running job's phase and a numerical Hessian's progress |
| Liveness | `process` (the process table, ORCA, xtb and CREST by program), `slurm` (`squeue --me`, matched by working directory), `mtime` (copied trees); it never claims a job is dead from mtime alone |
| Job kinds | Opt, OptTS, frequencies and thermochemistry, relaxed scans, IRC, NEB and NEB-TS, ORCA-DOCKER (one point per guest), QM/QM2 multilayer; xtb runs; CREST searches, including the conformers a running search has found so far |
| Writing jobs | `new` (a structure file, or a SMILES embedded with RDKit, charge and multiplicity from it); `derive` (from any geometry of any job: new keywords, another job's level with `--like`, relaxed scans, IRC, NEB-TS, single points, CREST searches with an ORCA level, `--inhess`); `dock` (ORCA-DOCKER with a bond bias toward the picked atoms); `build` (a fragment in place of picked atoms); `displace` (along a normal mode). Every writer makes a checked draft, never overwrites, and records Note and Provenance lines |
| Analysis | `barrier` (ΔE‡ and ΔG‡ from ORCA's thermochemistry, TST rates with a Wigner correction); `sites` (candidate reacting atoms by role, ranked by xtb Fukui indices, and whether the molecule is rigid); `connectivity` (bonds formed and broken); `compare` (RMSD and the atoms that moved most) |
| Shared view | The TUI publishes what it shows (job, geometry, picked atoms, group, pending edits, the geometry's energy) under `$XDG_STATE_HOME/orcamon`; `orcamon view` reads it; `orcamon focus` makes the TUI show a job, geometry, atoms, group or mode, or two partners side by side (`--beside`), and `b` goes back. Files only: no daemon, socket or multiplexer coupling |
| Changing a geometry | `edit` rotates a bond, sets a distance, angle or dihedral, or moves a group, refusing ring bonds, unbonded atoms and new contacts; groups come from walking the bond graph (`select`); the TUI holds several pending edits and writes one draft with `w` |
| Checks | `check` (electron count against multiplicity, every atom number the input uses, CPUs and memory, ORCA-DOCKER's method and BIAS order, an output a run would overwrite); `connectivity` |
| Running | `run` starts ORCA, xtb or CREST locally after the checks, detached, with a per-root environment file, refusing on a cluster login node; `stop` ends one job's process tree; neither submits to or cancels from a queue |
| Remote | `HOST:PATH` on every read command and the TUI: a mirror of only the files orcamon reads, synced by a short standard-library script over the person's own ssh, nothing installed remotely; write commands refuse on a remote root |
| Human tier | Textual TUI over ssh: every job live, a job tree with search and sort, convergence charts, the geometry in shaded braille text (no graphics protocol), normal-mode animation, the pair view, delete to the root's trash, notifications (bell, OSC 9/777, `--on-event` hook) |
| Agent tier | Standard-library-only core; shipped skill (`orcamon skill install`, `--check` detects staleness): `SKILL.md`, ten topic files (monitoring, editing, building, new jobs, CREST, barrier, multilevel TS, host relaxation, canonical layout, reaction) and a `reference.md` generated from argparse; 32 scenario evaluations in `docs/skill-evals/`, run on opencode, and one measured record (`hit_rate.md`) |
| Reaction workflow | `reaction.md`: two partners from SMILES, the reacting pair from `sites`, CREST conformers, ORCA-DOCKER, up to three encounter complexes followed at once through optimisation, coarse and fine scans, `OptTS Freq` (NEB-TS fallback), duplicate merging, IRC, endpoint `Opt Freq` and an exploratory `barrier`; all at GFN2-xTB with ALPB; one consent; ends in a Seed set and names the refinement routes without starting them (ADRs 0016, 0017) |
| Install | From a clone: `uv tool install` / `pipx`; extras `tui`, `procs`, `build`; Python 3.11+; MIT, with a `LICENSE` file. Not on PyPI |
| Not in scope | A command that chooses chemistry (the skill proposes, the person decides), DFT inside the reaction workflow, reactions whose coordinate is inside one partner, queue submission, property JSON, orbitals, spectra, a web UI, an MCP server |

## 3. The ecosystem, by what each tool is for

### 3.1 Live monitoring of ORCA output

| Tool | What it is | Evidence | Relation to orcamon |
|---|---|---|---|
| [MonitorOLive](https://github.com/AzuleneG/MonitorOLive) | Python module; plots SCF, Opt/OptTS and NEB-TS convergence in gnuplot windows, writes CSV, splits an `.out` by cycle or frequency block | README read; MIT, created 2026-08-04, 0 stars | Nearest direct competitor in intent. One file at a time, needs gnuplot, no status model, no JSON, no multi-job view. Still the nearest found in the third survey; no terminal UI for ORCA jobs was found. |
| [CCWatcher](https://ccwatcher.sourceforge.net/) | Qt GUI and CLI; live parsing and SCF energy plots for ORCA, Gaussian, Turbomole, Molpro, GAMESS, NWChem and others; multi-file comparison | Project site read; v1.3.2, site last updated 2015-04 | Dormant. Covers many programs, none deeply. |
| [SCFMonitor](https://cran.rstudio.com/web/packages/SCFMonitor/index.html) | R package; live SCF and optimization graphs | Search summary only | Gaussian logs only. |
| [WebMO](https://www.webmo.net/link/help/DisplayingJobs.html) | Web front end for many programs, ORCA included; a job manager shows queued, running, completed or failed | Help pages via search | A server-side platform; job status, not convergence triage. |

### 3.2 Job queues and schedulers (no ORCA knowledge)

[turm](https://pypi.org/project/turm), [slurm-monitor-top](https://pypi.org/project/slurm-monitor-top/),
[squint](https://pkg.go.dev/github.com/hiteshsahu/squint),
[slurmtui](https://pypi.org/project/slurmtui/0.1.4),
[spilot](https://pypi.org/project/spilot/), [swatch](https://lib.rs/crates/swatch),
[slurmer](https://rust-digger.code-maven.com/crates/slurmer) and stui show the
Slurm queue and tail stdout. Search summaries only. They tell you a job is
`RUNNING`; they cannot tell you it stopped converging. orcamon's SLURM probe
is a liveness input, not a queue manager, and is complementary. Generic MCPs
for [Slurm](https://claudemarketplaces.com/mcp/io.github.iowarp/slurm-mcp)
and for [cron/timer failures](https://claudemarketplaces.com/mcp/temurkhan13/silentwatch-mcp)
exist in the same vein, as does the
[autoslurm](https://github.com/aimat-lab/agent-skills) agent skill.

### 3.3 Finished-output parsers and the official library

| Tool | Notes | Evidence |
|---|---|---|
| [faccts/opi](https://github.com/faccts/opi) | ORCA Python Interface, by FACCTs. Creates input, runs ORCA and parses output through ORCA's JSON; JCTC paper; v2.0.0; 191 stars; requires ORCA 6.1.1+. Has an output "grepper" with patterns for markers such as the optimization-converged line. Links an MCP docs page. | README and [docs](https://www.faccts.de/docs/opi/docs) read; `grepper` not read |
| [cclib](https://github.com/cclib/cclib) | The standard multi-program parser; underpins aiida-orca and many pipelines | Existence confirmed by code search; not read |
| [ChemParse](https://github.com/ChemParse/ChemParse), [orca_parser](https://github.com/avanteijlingen/orca_parser), [ORCAParser](https://github.com/HenriqueCSJ/ORCAParser), [FAIRmat nomad-parser-orca](https://github.com/FAIRmat-NFDI/nomad-parser-orca) | Smaller or domain-specific parsers | Repository descriptions only |
| [radi0sus/orca_ir, orca_uv, orca_orb, ...](https://github.com/radi0sus/orca_ir) | Single-purpose plotters and extractors | Descriptions only |

All of these assume a finished output and return values. None models "is it
still going", and none is aimed at an agent.

### 3.4 Terminal molecule and mode viewers

| Tool | Notes | Evidence |
|---|---|---|
| [MolTUI](https://github.com/kszenes/moltui) | Unicode terminal viewer for geometries, **trajectories**, **orbitals** and **normal modes**, molecules and crystals, built for ssh. Reads XYZ, CIF, ZMAT, Cube, Molden, Gaussian `.fchk`, ORCA `.gbw` (needs `orca_2mkl`) and ORCA `.hess`, TrexIO. Geometry sidebar with distances, angles, dihedrals; PNG export. MIT, 147 stars, 12 forks, Zenodo DOI. **Does not read ORCA `.out` logs, follow a running job, emit JSON or edit geometry** (README, second survey). | README read twice |
| [vimol](https://pypi.org/project/vimol/), [timol](https://pypi.org/project/timol/), [asciiMol](https://www.linuxlinks.com/asciimol-terminal-based-molecule-viewer/), [ProteinView](https://gitblind.noratr.app/001TMF/ProteinView) | vimol: Kitty-graphics viewer and editor for `.xyz`/`.pdb`/`.mol`/`.sdf`; timol: a Textual viewer; asciiMol: ncurses; ProteinView: PDB/CIF with a Kitty mode | Search summaries only (PyPI pages did not load) |
| [briling/v](https://github.com/briling/v) | X11 viewer with vibration animation, reads outputs through cclib | README read; a GUI, not a terminal tool |
| Avogadro 2, Chemcraft, ChimeraX | The viewers [ORCA's own manual recommends](https://www.faccts.de/docs/orca/6.1/manual/contents/quickstartguide/gui.html); ORCA has no GUI. Chemcraft shows each optimization step's geometry, animates modes and plots SCF convergence | Manual and Chemcraft site via search |

Terminal viewing is now a crowded field. MolTUI works from **files**
(`.hess`, Molden, `.gbw`), not from a job's live log; orcamon takes modes and
geometries from the running job's own output and adds the QM/environment
layers, picking shared with an agent, and edit previews.

### 3.5 Agent tooling for ORCA and for computational chemistry

| Tool | What it does | Monitors a running job? | Evidence |
|---|---|---|---|
| [ORCA MCP server](https://github.com/PhelanShao/orca-mcp-server) | `generate_input_file`, `validate_input_syntax`, `suggest_keywords`; a sibling xtb MCP server by the same author writes xtb inputs | No | Description read; 19 stars |
| [AI4S-agent-tools `ORCA_tools`](https://github.com/deepmodeling/AI4S-agent-tools/tree/main/servers/ORCA_tools) | MCP server with two tools: run a calculation in a temp directory and return file paths; retrieve content from an output | No | README and tool list read |
| [chemtoolsmcp](https://github.com/charliecpeterson/chemtoolsmcp) | MCP server with 323 tools over NWChem, OpenMolcas, DIRAC, GRASP, QE, QMCPACK; ORCA "experimental" via shared parsers. Parses, drafts inputs, plans recovery from failed runs, submits to Slurm with approval-gated launch. No TUI, no geometry editing | Through its own execution handles | README read; 1 star |
| [Rowan MCP](https://glama.ai/mcp/servers/k-yenko/rowan-mcp) | Agent access to Rowan's cloud calculations: energies, optimisations and frequencies (omol25, xtb, psi4), conformer searches, scans, docking, a double-ended TS search from reactant and product, IRC | Rowan's own jobs | Listings read (third survey); Rowan's own documentation not read |
| [QCViz-MCP](https://glama.ai/mcp/servers/byjzgdwccz) | Orbital analysis with PySCF and output parsing with cclib, ORCA included, for Claude Desktop | No | Listing only |
| [dft-skills-market](https://github.com/sylcliff/dft-skills-market) | Prompt-level skills for ORCA/VASP/QE/Gaussian/CP2K: input generation, `output-parse`, `error-diagnosis`, Slurm templates | No (guidance, not a tool) | README read; 8 stars, created 2026-05 |
| [ALKYL](https://github.com/Kdevos12/ALKYL) | Claude Code plugin; a `qm-dft` skill writes ORCA 6.0 inputs and a script parses finished outputs (energy, frequencies, thermochemistry); py3Dmol for viewing | No | README read; 6 stars |
| [AtomisticSkills](https://github.com/learningmatter-mit/AtomisticSkills/blob/main/.agents/skills/chem-dft-orca-singlepoint/SKILL.md) | MIT skill collection (2026-05) including an ORCA single-point skill | No | Search result only |
| [aimat-lab/agent-skills](https://github.com/aimat-lab/agent-skills) | xtb, MD, GNN and `autoslurm` skills; no ORCA | Slurm queue only | README read; 1 star |
| [DELFIN](https://github.com/ComPlat/DELFIN) | AI-orchestrated platform: SMILES in, properties out. Dashboard job-status tab, automatic ORCA error recovery from the last checkpoint, geometry sanity and topology checks, a read-only **correctness critic** (saddle points, spin contamination, unconverged SCF, wrong TS imaginary-mode count); variant selection left to the person | Inside its own workflow | README and `result_critic.py` header read; 9 stars, 4,400+ commits |
| [catgo-LRG](https://github.com/Hello-QM/catgo-LRG) | Tauri/Svelte workbench with an AI assistant, workflow DAG and HPC submission, driving VASP, ORCA, CP2K and others; 205 stars | Inside its own platform | Description only |
| [Hello-QM ORCA skills](https://www.skillsdirectory.com/skills/hello-qm-neb-ts) | Claude Code skills routing to opt, NEB-TS and freq workflows; status comes from the CatGo engine | Via CatGo | Page read |
| [dft-autopilot-mcp](https://github.com/The66user/dft-autopilot-mcp) | MCP for QE/VASP/Gaussian over Slurm; `check_job_status`, `download_job_results` | Queue state only; no ORCA | README read |
| [El Agente Q](https://arxiv.org/abs/2505.02484) | Aspuru-Guzik group (Matter, 2025). LLM multi-agent system with hierarchical memory; ORCA input and execution agents that retry after errors; over 87% task success on course exercises | Retries submissions; detail not given | Abstract and search summaries |
| [El Agente Quntur](https://arxiv.org/html/2602.04850) and [Estructural](https://arxiv.org/abs/2602.04849v1) | Quntur: 58 agents and 34 tools on Claude Opus 4.5, full control of ORCA 6.0 over Slurm, TS searches, IRC, barriers and kinetic isotope effects; **source non-public** "for reasons separate from commercialization", an alpha cloud platform planned. Estructural: agent geometry generation and editing through domain tools and vision-language models | Diagnoses failures and retries; monitoring not described | Quntur's main text read (third survey); Estructural abstract only |
| [ChemGraph](https://arxiv.org/pdf/2506.06363) | Argonne (Communications Chemistry, 2026). LangGraph ReAct agent over ASE, ML potentials, tight-binding and DFT: structure generation, optimisation, vibrations, thermochemistry; multi-agent decomposition lets small models match GPT-4o on some tasks | Inside its own workflow | Search summaries of the paper |

The pattern holds: agents are given ORCA as a tool to **write inputs for and
run**, and platforms that embed monitoring do it privately. The standalone
piece that answers "what is this running job doing", and lets a person and an
agent look at it together, is still missing elsewhere. Quntur is now the
closest rival for what an agent does with ORCA, and it is a closed platform,
not a tool a person's own agent can call.

### 3.6 A person and an agent on one structure

The neighbours of the shared view (`view`, `focus`, picking, drafts in the TUI).

| Tool | What it does | Relation to orcamon |
|---|---|---|
| [ChimeraX driven by Claude](https://www.rbvi.ucsf.edu/chimerax/data/claude-dec2025/claude_mcp.html) | MCP; Claude turns requests into ChimeraX commands. The UCSF page notes it is slow and often wrong, and pitches it at new ChimeraX users | The agent drives the viewer; the page does not mention it reading the person's selection. Biomolecular, no job |
| [PyMOL-MCP](https://mcpservers.org/fr/servers/vrtejus/pymol-mcp), [Molecule-MCP (chatmol)](https://cdn.jsdelivr.net/gh/chatmol/molecule-mcp@main/README.md) | Socket-based control of PyMOL and ChimeraX from Claude | As above |
| [MoleCode / AtomFlow / AtomChat](https://arxiv.org/pdf/2605.16480) | Research system (2026-05): an explicit molecular graph that the person and the agent both select and edit; AtomChat lets the person select atoms and ask or edit in language | Closest in concept. Molecular graphs, not geometries of a running QM job; open-source status not established |
| [MolecularCanvas](https://arxiv.org/pdf/2608.00393) | Direct manipulation to express edit intent to an LLM, for drug design | Same idea, 2D drug design |
| El Agente Estructural | Agent edits 3D structures with tools and a vision model | No person in the loop; part of a platform |

None of these is tied to a calculation that is running, uses ORCA's own atom
numbers, or hands the agent a ready `measure` or `edit` command for exactly
the geometry on the person's screen. None shows two reaction partners with a
proposed reacting pair for the person to confirm or re-pick, as the pair view
does.

### 3.7 Workflow engines (neighbours, not competitors)

pysisyphus, AiiDA ([`aiida-orca`](https://pypi.org/project/aiida-orca),
with a restart work chain and error handlers), quacc, `chemsmart`,
AaronTools, QMatSuite and similar drive ORCA and parse results as part of a
pipeline. They own the job lifecycle, so they do not need an external
monitor; a user running jobs by hand, from a homelab or a shell, does. This is
also who might one day call orcamon. autodE, listed here in the earlier
surveys, moved to 3.8: with `reaction.md` it is a competitor.

### 3.8 Reaction and transition-state exploration

New in the third survey, extended by the fourth. These find transition states
with little or no manual setup; the column that matters most is whether the
product must be given.

| Tool | Input | Product needed? | Levels and programs | Published evidence | Relation to orcamon |
|---|---|---|---|---|---|
| [autodE](https://github.com/duartegroup/autodE) | Reactant and product SMILES | Yes | ORCA, Gaussian, NWChem, Q-Chem; xtb or MOPAC as the low level | Angew. Chem. 2021; MIT, 216 stars | The nearest open engine that drives ORCA. Samples conformers and builds association complexes. Its TS check is a quick displacement along the mode, not an IRC, and users report checking the TSs by hand ([#340](https://github.com/duartegroup/autodE/issues/340)) |
| [TS-tools](https://github.com/chimie-paristech-CTM/TS-tools) | A file of reaction SMILES | Yes | xtb and CREST; optional DFT through Gaussian 16; no ORCA | Stuyver, J. Comput. Chem. 2024: **95% success at xtb** on a mono- and bimolecular benchmark; MIT, 29 stars | Its benchmark set is the obvious external yardstick for `reaction.md` (7.2) |
| [FIRECODE](https://pypi.org/project/firecode) (formerly [TSCoDe](https://tscode.readthedocs.io)) | The molecules and the reacting atoms | No | Its own ensemble embedding and refinement through external calculators | PyPI and docs; renamed at 1.0.0 (2024-07) | Builds the arrangements of two or three molecules a TS needs; overlaps `dock` and the encounter complexes |
| [aRST](https://chemrxiv.org/engage/chemrxiv/article-details/680597f750018ac7c565d041) | Two reactants | No | Atom-partitioned frontier-orbital features from cheap electronic structure | ChemRxiv 2025-04, not peer reviewed: **about 97%** reproducing reference reaction outcomes; feature code in the SI, the package not found | **The same idea as `sites`**: choose the reacting atoms of a bimolecular reaction from frontier-orbital indices. Published, with a number |
| [SCINE Chemoton](https://arxiv.org/html/2403.02865v3) | One or more molecules | No | Its own database and calculators; the NT2 algorithm scans along reactive atom pairs for TS guesses | Chemoton 2.0 (2022); a 2025 radical-molecule study; a "steering wheel" for human guidance | **The nearest engine to `explore`**: bond-based elementary steps, TS guesses, network scale. No cheap product-screen tier and no person-in-the-loop gates |
| [KinBot](https://github.com/zadorlab/KinBot) | One molecule, gas phase | No | Gaussian, Q-Chem, ORCA and UMA/FairChem; reaction-family heuristics propose saddles and IRC validates them | Van de Vijver & Zádor, *Comput. Phys. Commun.* 2020; Zádor et al., *J. Phys. Chem. A* 2023; v2.4.1, 64 stars | Closest to #286's one-molecule case and the nearest engine that maps a multiwell PES from one structure; families, not every bond change, and no two-partner docking |
| [RMG](https://github.com/ReactionMechanismGenerator/RMG-Py) | Species plus a reaction-family database | No | Python; rate rules and thermo groups, optional QM through ARC | RMG v3.0, *Int. J. Chem. Kinet.* 2021; 540 stars | Enumerates reactions from a family database and gets rates from rules, not a TS per reaction; the mechanism-scale cousin of `explore`'s enumeration |
| [ReactionAtlas](https://arxiv.org/abs/2606.30778) | A handful of seed molecules | No | A diffusion-model TS proposer and an ML force field (MD-ET), PBE0 refinement with ORCA and pySCF; GPU | arXiv 2026-06, preprint: about 47,000 reactions from 8 seeds; 86% of rearrangement TSs and 41% of bond-making/breaking ones valid before DFT | The new scale reference for rule-free discovery; MLFF, vacuum, network-scale, with no per-pair enumeration, screen or human gates |
| Savoie group (Zhao 2021; Woulfe 2025) | Reactants | No | Reaction prediction from scratch plus kinetics-guided exploration, ML potentials | *Nat. Comput. Sci.* 2021; *J. Chem. Theory Comput.* 2025 | The closest published version of "rank the candidates before spending on TS"; research code, not packaged for a person's own ORCA |
| [SCM Reaction Discovery](https://www.scm.com/tools/reaction-discovery/) | Reactants | No | ReaxFF or another AMS engine, nanoreactor or lattice-deformation MD, ChemTraYzer2, product ranking | Product page, AMS 2026 | The nanoreactor made commercial, with a ranking layer; dynamics-based, so no enumeration guarantee and no TS for each product |
| [AutoMeKin](https://github.com/emartineznunez/AutoMeKin) | One molecule, or a few | No | Low-level MD, then TS search and refinement; Gaussian, ORCA | *J. Comput. Chem.* 2021; a 2026 update in *J. Chem. Theory Comput.*; 38 stars | MD-based discovery like the nanoreactor; no bounded enumeration and no per-pair workflow |
| YARP (Purdue) | Reactants | No | Reaction-network exploration | APS 2021 abstract: pathways reproduced without heuristics, about 100x cheaper than its benchmarks | Network scale; abstract only |
| [Schrödinger AutoTS](https://www.schrodinger.com/platform/products/ms-autots/) | Reactant and product | Yes | Commercial; a template library, optional IRC | Product page | Commercial, closed |
| Rowan (3.5) | Reactant and product | Yes | Cloud | Listings | Double-ended, on Rowan's servers |
| El Agente Quntur (3.5) | Natural language | Varies | ORCA 6.0 | Its two NEB case studies produced no TS until the user supplied the endpoints | An agent platform, not an engine |

Also seen: [FASTCAR](https://pubs.rsc.org/en/content/articlepdf/2024/cp/D4CP01721H)
(CREST and sPyRMSD along a reaction profile, with Gaussian 16), xtb's own
[`dock`](https://xtb-docs.readthedocs.io/en/latest/_sources/xtb_docking.rst.txt)
submodule, and a
[2026 Digital Discovery paper](https://pubs.rsc.org/en/content/articlehtml/2026/dd/d5dd00506j)
on automated TS searches for bimolecular reactions in the liquid phase, which
notes that string methods need much manual setup.

The pattern: every engine is a program a script calls, built for many
reactions without a person. Most need the product. The single-ended ones
(Chemoton, aRST) choose reactive atoms and scan between them, as the old
`reaction.md` did; KinBot starts from one molecule and a family library. The
fourth survey's generative and dynamical entries (ReactionAtlas, the
nanoreactor family, SCM's commercial wrapper, AutoMeKin) need neither a
product nor a named pair, but work at network scale and guarantee no
per-reaction result. `explore` is a fourth position: every Bond-change set
within bounds for one pair, a cheap product screen, then the TS chain on the
top K, with the person at three consent points. Chemoton is the nearest
engine, and ReactionAtlas the nearest evidence that rule-free discovery
scales; none was found that combines the bounded per-pair enumeration, a
separate screen tier and the person-in-the-loop gates on the person's own
ORCA.

### 3.9 The literature orcamon's guardrails answer

- **[El Agente Quntur](https://arxiv.org/html/2602.04850)** (2026-02) is the
  most direct evidence. Its baseline was Claude Code on the same model
  (Claude Opus 4.5), with ORCA skills for file preparation and execution and
  web search, but no skills written for the benchmark. Across 17 tasks, five
  runs each, Quntur scored 90.5/100 and Claude Code 61.7, and Quntur used
  28.3 million tokens on average to Claude Code's 110.4 million; a higher
  reasoning setting did not help Claude Code. The baseline's failures, with
  the orcamon mechanism aimed at each:

  | Failure in the Claude Code baseline | orcamon's answer |
  |---|---|
  | Incomplete or unconverged branches carried into the analysis as if successful | Status and attention flags; `wait`; the skill's run rules end a chain on a failed job |
  | Imaginary modes kept; structures never frequency-checked | `freqs`, `minimum_imaginary`, `ts_imaginary`, `freq_missing`; the TS gate and endpoint gate in `reaction.md` |
  | Inconsistent reference states for barriers; wrong units or thermochemical references | `barrier` takes the three jobs and reports ΔE‡ and ΔG‡ with the standard-state term named; that term is itself wrong for complex endpoints today (#241), which shows the value of one place to fix it |
  | Fixed or insufficiently relaxed structures | `derive` writes each step from the previous job's geometry; drafts carry Provenance lines |
  | Geometric reasoning, which the authors call "a major bottleneck", especially for multi-coordinate TSs | `sites`, `measure`, `select`, `dock`; the skill forbids counting atoms or writing coordinates |

  Quntur itself "was not error-free": some of its Pt TS results are likely
  wrong, it misidentified identical structures, and it proposed an
  infeasible mechanism before revising it.
- [Dral, Nawaz and Ullah, "Science Done on a Machine by a Machine"](https://arxiv.org/abs/2608.18508)
  (2026-08): about 50 agentic systems for computational chemistry; names
  monitoring, verification and trust as open problems, and suggests generalist
  agents may make specialised systems unnecessary.
- [False success in LLM agents](https://arxiv.org/pdf/2606.09863) (2026-06):
  agents claiming completion while the environment shows failure account for
  44-52% of failures on tau2-bench and 75.8% on AppWorld.
- [Deterministic gates](https://arxiv.org/pdf/2607.07405) and
  [pre-action verification](https://arxiv.org/pdf/2609.11957) (2026): cheap
  deterministic checks before an action takes effect are an effective,
  underused form of oversight.
- Seen only as search results: an agent benchmark on
  [multireference calculations in ORCA](https://arxiv.org/pdf/2609.13357)
  (2026-09) and [TSBench](https://arxiv.org/pdf/2609.08503) (2026-09), a
  benchmark of LLM understanding of reaction mechanisms.

ORCA's output is a rich source of false success: "ORCA TERMINATED NORMALLY"
after MaxIter, several energies per QM/XTB geometry, scan cycles that restart,
imaginary modes from a Hessian recomputed mid-optimization, a `Freq` job that
finishes with no frequencies. Search summaries only for the papers other than
Quntur's; claims here are limited to their abstracts.

## 4. Where orcamon is distinct

Ranked by how confident the claim is.

1. **A status model for unfinished output**, with liveness from the process
   table or `squeue` and an explicit refusal to call a job dead from mtime
   alone, now for xtb and CREST runs too. Still not found anywhere.
2. **A shared view between the person and the agent** over a live job:
   picking by number or click, `view` with ready `measure`/`edit` commands for
   the geometry on screen, `focus` to put a job, geometry, atoms, group or
   mode in front of the person, the pair view for two partners, drafts shown
   before they run, `b` to go back. No equivalent found for quantum
   chemistry (section 3.6).
3. **Guardrails as deterministic gates**: flags that say a finished job is
   not good, `connectivity` for bonds a run formed or broke, `edit` that
   refuses ring bonds, unbonded atoms and new contacts, writers that never
   overwrite and record where each draft came from, `check` before `run`,
   `run` that refuses an already-running job or a login node, and a skill
   that tells the agent not to compute coordinates or count atoms. DELFIN's
   critic and chemtoolsmcp's approval-gated launch are the nearest, both
   inside larger systems. Quntur's baseline (3.9) is a measured picture of
   what goes wrong without them.
4. **A reaction workflow a person can follow, steer and stop.** Two SMILES to
   a Seed set: the agent proposes the partners and the reacting pair, the
   person confirms them in the pair view, one consent covers the run, and
   every step is a checked draft the person can see. It is single-ended,
   follows up to three encounter complexes rather than the best-binding one,
   gates the TS on one imaginary mode that moves the pair, merges duplicate
   TSs by energy, frequency and pair distance, and labels every barrier
   exploratory. The engines in 3.8 do more reactions with less attention;
   none was found that does one reaction with a person this way.
5. **A stable, versioned contract**: `--json` with units in key names, a
   `schema` integer (now 7, with a history in the README), closed flag codes,
   defined exit codes, and `wait` with a timeout under an agent shell's
   ceiling.
6. **The pitfalls of ORCA's output are handled, and tested**: four energies
   per QM/XTB geometry, the QM/QM2 total rather than the QM1 region, scan
   cycles that restart, IRC and NEB paths (NEB is rewritten every iteration),
   Hessians recomputed mid-optimization labelled rather than flagged,
   imaginary modes counted without a cutoff, ORCA-DOCKER's guest-first BIAS
   order and one point per guest, a `Freq` job with no frequencies. This
   accumulated knowledge is the hardest part for a newcomer to copy.
7. **One `JobReport` for both tiers**, so the TUI summary and `orcamon show`
   cannot disagree.
8. **A skill released with the tool, and measured**: generated from the
   parsers, its examples executed by the tests, checked for staleness, with
   32 scenario evaluations and a hit-rate record for the pair choice. Every
   other skill found (ALKYL, AtomisticSkills, dft-skills-market, Hello-QM)
   is hand-written prose with no evaluation. It runs on more than one agent:
   the real sessions and the hit-rate record use opencode with DeepSeek.
9. **Licence-clean by construction**: orcamon runs the ORCA, xtb and CREST
   the person installed, ships none of them, and keeps real ORCA output out
   of the repository. Cloud platforms (Rowan, Quntur's planned one) run
   calculations on their own servers instead.
10. **Remote roots with nothing installed remotely**: the person's own ssh, a
    mirror of only the files read, incremental `.out` transfer. WebMO, DELFIN
    and catgo need a server or platform.
11. **Low-friction install**: a standard-library core, no gnuplot, optional
    extras.

## 5. Where orcamon is not distinct

- **Normal-mode and trajectory viewing.** MolTUI is broader (orbitals, many
  formats, crystals) and maintained as its own project, and vimol, timol and
  asciiMol crowd the same space. Treat orcamon's viewer as a convenience
  that shows the job's own geometry and modes, carries the QM/environment
  layers and serves the shared view; do not extend it toward orbitals or
  crystals, where MolTUI would always win.
- **Parsing a finished job into values.** OPI is official and cclib is the
  standard. orcamon's README is right that its numbers are for monitoring and
  triage, and that quoted numbers should come from ORCA's structured output.
- **Convergence plots.** MonitorOLive and CCWatcher do this; orcamon's chart
  is better integrated (scrubbing, multi-job) but not a new capability.
- **Input generation as such.** Several MCP servers and skills write ORCA
  inputs, and OPI writes them officially. orcamon's writers differ in that
  each starts from a job or a SMILES, is checked, never overwrites and
  records its provenance; writing an input is not the distinction.
- **Running jobs as such.** Platforms and MCP servers run calculations;
  orcamon's `run` matters only because of the checks in front of it.
- **Reaction throughput.** autodE and TS-tools run lists of reactions from a
  script, and Chemoton explores whole networks. `reaction.md` runs one
  reaction with a person; it should not be judged, or extended, as a
  screener.
- **Choosing the reacting atoms.** aRST publishes the same frontier-orbital
  idea as `sites`, with a 97% figure; `sites` is distinct only in handing its
  ranked candidates to an agent and a person, not in the method.

### 5.1 Rendering: MolTUI against orcamon

Read from source (MolTUI `image_renderer.py` and `app.py`; orcamon
`tui/geometry_text.py`) in the first survey and by the later survey that
deleted orcamon's own pixel path (ADR-0014). **Neither was run for this
comparison**, so statements about how the output looks are inferred from the
code.

**MolTUI draws one shaded 3D image and converts it to text.** A numpy
z-buffer rasteriser renders spheres with Blinn-Phong shading (ambient,
diffuse, specular) and shaded cylinders for bonds. The frame is sized
`cols*2` by `rows*4` pixels, one pixel per braille dot. Each terminal cell then
takes:

- its **shape** from the hit mask: the braille character whose dots are the
  ones that touched a surface, so the silhouette is drawn at 2x4 dots per
  cell and occlusion comes from the z-buffer;
- its **colour** from the mean of the covered dots, as 24-bit RGB.

The result is lit, depth-occluded spheres in any truecolor terminal, with no
graphics protocol, so it survives tmux, mosh and any ssh path. The limit is
that shading is per-cell colour, since a cell averages its dots into one.

**orcamon has one renderer, in text.** `geometry_text.py` is not a rasteriser:
a cell is a braille character over a 2x4 dot grid, so occlusion is a dot's
depth, not a z-buffer over pixels. Atoms are filled discs, however small: a
ring around an inked inside, shaded in four tones built from the same
ambient, diffuse and specular terms the pane's light gives, with bonds as
braille lines and every cell in 256 colours. It carries fog,
separate QM and environment layers, a see-through mode, silhouette rings, the
picks' rings and labels, and distance labels, all in pure Python with no
numpy. It is the whole product: there is no pixel mode to switch to, and
`orcamon snapshot` renders through the same module.

| | MolTUI | orcamon |
|---|---|---|
| Look in tmux, mosh, plain terminals | Shaded spheres via braille plus truecolor | Shaded braille dots plus filled atoms, 256 colours |
| Needs a graphics protocol | No | No |
| Occlusion in the text path | Yes (z-buffer hit mask) | Yes (a dot's depth) |
| Specular highlights, adjustable lighting | Yes | Yes, four fixed tones from one light |
| Fog, see-through | No | Yes |
| QM and environment layers | No | Yes |
| Picked atoms, shared with an agent | No | Yes |
| Edit preview | No | Yes |
| Dependencies for the viewer | numpy | none beyond the TUI's own |
| Source of the geometry | A file you open (XYZ, Molden, `.hess`, and others) | The running job's own log |
| Orbitals, periodic cells | Yes | No |

**What this means for orcamon.** The text pane was once the weak point
against MolTUI's truecolor image, and it no longer is: the shaded braille
renderer runs in any terminal, needs no graphics protocol, and costs a few
tens of KB and 16-33 ms a frame at 100x40 cells (ADR-0014 carries the
measured figures against the deleted pixel path). Its limits are the ones a
cell alphabet has: a cell is one character and one colour, so two atoms that
share a cell lose the dots of one, and 256-colour entries stand in for the
exact colours. What it does not have, and does not plan, is a rasteriser
under a second name.

## 6. Risks

| Risk | Likelihood and effect | Mitigation |
|---|---|---|
| **Scope drift into a platform** | It happened, by decision. The second survey put conformer searches and pipelines outside the boundary; the skill now runs both, and `reaction.md` is a pipeline. The commands stayed deterministic, one step each, and the chemistry lives in the skill behind a consent. A platform still competes with DELFIN and El Agente and loses. | Write the boundary as it now stands (7.1); decide it in #134 and #140. |
| **No end-to-end evidence for the reaction workflow** | Real. The competitors in 3.8 publish success rates; orcamon has a toy chain (ADR 0017) and one hit-rate record for the pair. A claim of a niche without a number is a claim. | The benchmark runs in 7.2. |
| **One reaction coordinate** | Real. A distance between one atom on each partner cannot describe a concerted reaction that changes several coordinates; cycloadditions scored 0/6 in the pair record, and epoxide opening fell to 1/6 with `sites` against 6/6 without. Quntur names multi-coordinate TSs as its own hardest case. | Say so in the skill (it does), measure it (7.2), and decide whether a second coordinate belongs in the workflow before adding one. |
| **The ORCA licence caps the audience** | Certain. ORCA is free for academic and private use only; for-profit work needs a commercial licence, and its output is licensed DATA. | Stay licence-clean (4.9); settle the written position in #248. |
| A competitor wraps cclib/OPI in a JSON CLI | Plausible; small effort for them. Would cover finished jobs only. | Keep the live-state, shared-view and ORCA-quirk lead; keep the contract stable; publish the status model. |
| FACCTs adds monitoring or workflows to OPI or ORCA itself | Possible; they are the authority on the format, and ORCA already ships DOCKER and NEB-TS, which orcamon's workflow uses. | Track OPI and ORCA releases. If they add a status API or a workflow, consume it instead of competing. |
| A closed agent platform reaches the same users first | Possible: Quntur plans an alpha cloud platform, and Rowan already offers TS searches. | Stay the layer under the person's own agent, on the person's own ORCA; that is where a platform cannot follow. |
| A viewer gains an agent channel | MolTUI or a ChimeraX/PyMOL MCP could add "read the selection". | They would still lack the live job, the flags and the guarded edits; keep those ahead. |
| Output format drift in new ORCA versions | Certain over time. orcamon parses text markers. | `python -m orcamon.validate ROOT` over real trees on each new ORCA release; synthetic fixtures in `test_monitor.py` for each marker. |
| The agent side is skill shaped | The skill installs to `.claude/skills`; agents read skills differently or not at all. | opencode already drives orcamon in real sessions; add other install targets on request, and a thin MCP wrapper (7.4). |
| The tool is known by one user | Real. 0.1.0, not on PyPI, no release. | Publish (7.3). |
| Name collisions | `orcamon` is **not registered on PyPI** (checked 2026-10-01, 2026-10-02 and 2026-10-25: 404). GitHub has unrelated `orcamonitor` and `orcamonsta` repositories. | Reserve the name when publishing. |

## 7. Development implications

Ordered by expected value, not effort. None is committed; each is a
suggestion for the next planning round.

### 7.1 Say what orcamon is, and where it stops

1. **Write the boundary down as it now stands**, in the README and
   `CLAUDE.md`: *a command does one deterministic thing to a job directory
   and never chooses the chemistry; the skill may propose chemistry, and the
   person decides at a gate.* `new`, `derive`, `dock`, `run` and `stop` are
   inside it; a command that picks a method, or a workflow that runs without
   the person's consent, is not. This is #134 and #140.
2. **Lead the README with the shared loop**, not "watch and query": the
   person picks two atoms and says "make this 2.1 Å", or names two molecules
   and confirms the reacting pair the agent shows in the pair view; the agent
   writes a draft; the draft appears in the TUI; the person approves; `run`,
   `wait`, `connectivity`. Record it as an asciinema cast or GIF. No other
   tool found can show this.

### 7.2 Prove it

3. **Run a published benchmark through `reaction.md`.** TS-tools' set of
   mono- and bimolecular reactions, bimolecular subset, at GFN2-xTB: take
   the two partners from each reaction's reactant side, run the workflow, and
   score whether a passing TS's IRC product matches the reference product.
   That gives a number beside TS-tools' 95%, and shows where the one-distance
   coordinate fails. Once `explore` ships, the same record is where Chemoton's
   published network results can be compared: its funnel (Candidates, stable,
   under the ceiling, pushed, reached the product, NEB-TS, TS, reference) is
   what makes the two comparable.
4. **Replay Quntur's comparison where it overlaps.** Claude Code bare
   against Claude Code with orcamon, on the benchmark's tasks that orcamon's
   commands cover (barriers, TS searches, frequencies), scored with their
   rubrics. Their data is in a Borealis repository; the tasks and rubrics are
   in an appendix this survey did not read. Either outcome is worth knowing:
   if the skill and commands close most of the gap, it is the evidence for
   the bet in section 1; if not, it says what is missing.
5. **Measure the guardrail claim.** A small benchmark of synthetic trees with
   traps (MaxIter then normal termination, QM/XTB energies, restarted scan
   cycles, a mid-optimization Hessian, a bond that formed unasked, a wrong
   atom number in an edit, a `Freq` job with no frequencies), run by an
   agent with `grep` and by an agent with orcamon, scored on false success.
   Keep it outside the test suite, which never starts an agent.
6. **Extend the pair record.** The record's weak classes (cycloaddition 0/6,
   epoxide opening 1/6 with `sites`) against aRST's features, on a larger
   set and more than one model.
7. **Publish the status and flag semantics as a specification**, separate from
   the code: what each status means, which evidence decides it, which flags
   exist and when each fires. The README tables are a start.
8. **Cross-check the finished-job values against an independent parser.** Run
   orcamon and OPI (or cclib) over the same finished outputs and compare final
   energy, convergence and frequencies; test-only, out of the core.
9. **Version coverage.** State which ORCA versions orcamon is tested against,
   and keep synthetic samples of 5.x and 6.x markers in the fixtures. Reading
   5.x logs on old clusters, which OPI does not, is worth checking rather than
   assuming.
10. **More failure modes.** SCF non-convergence trajectories (oscillation
    versus slow creep), DIIS stalls, disk or memory errors, MPI aborts, jobs
    killed by a walltime. Each needs a real output to test against, kept out
    of the repository.

### 7.3 Publishing

11. **The minimum release:** a PyPI release under the reserved name, a tagged
    version, a changelog tied to `schema`, and a related-work section in the
    README taken from sections 3 and 5 here. The `LICENSE` file the second
    survey found missing is now in place.
12. **Make it citable**: a Zenodo DOI per release (MolTUI has one), and a
    paper once item 3 or 4 has a number: JOSS for the tool, or Digital
    Discovery for "deterministic instruments for a general agent", set
    against Quntur's framework.

### 7.4 Follow the work to the cluster, and close loops already opened

13. **Write commands on a remote root and queue submission.** `run` refuses
    on a login node and every write command refuses on `HOST:PATH`, but the
    cluster is where most ORCA users run. Submission from a script template
    the person writes (sbatch), with the same checks in front, stays inside
    the boundary; resource planning does not. The reaction workflow's
    three concurrent chains make this more pressing.
14. **A deterministic restart draft.** Mostly done: `derive` writes a new job
    from any geometry of a job, with its level (`--like`) and its Hessian
    (`--inhess`). Reading the old orbitals (MOREAD) is not checked.
15. **Hand over to OPI at the finish.** When a job has finished and ORCA's
    property JSON exists, `show` could report the official values next to
    its own, behind an optional dependency. This narrows the "monitoring
    numbers only" caveat without competing with OPI.
16. **A thin MCP wrapper**, optional and separate from the core, that shells
    out to the existing commands. Lower priority than the skill: the shared
    view assumes an agent with a shell beside the TUI.

### 7.5 Learn from MolTUI, and interoperate instead of competing

17. **Keep the shaded braille renderer the only one** (section 5.1): the
    prototype it came from is now the product, recorded in ADR-0014, and a
    second renderer is a new decision with its own record.
18. **Hand off to MolTUI for rich viewing**: a documented one-line command, or
    a helper that points it at the job's `.hess`, `.gbw` or written XYZ.
19. **Emit what workflow engines can consume.** `show --json` already does;
    document it for autodE/pysisyphus/AiiDA users as a liveness probe for
    jobs they launched, and the Seed set as a starting point autodE or
    TS-tools users could refine.

### 7.6 What not to do

- Do not put a chemistry decision in a command. Methods, basis sets, the
  reacting pair and the next step are the person's, proposed by the agent
  through the skill; a command stays deterministic.
- Do not run DFT inside the reaction workflow, or quote its numbers as a
  result. The Seed set is a starting point; refinement is the person's next
  decision (ADR 0017).
- Do not become a reaction screener. Throughput belongs to autodE, TS-tools
  and Chemoton.
- Do not add other quantum-chemistry programs. Depth on ORCA's output is the
  moat; breadth is chemtoolsmcp's and cclib's. xtb and CREST are read as the
  runs beside ORCA's, not as a second front.
- Do not add orbitals, spectra or a web UI.
- Do not import thesis-specific rules (the project memory already records
  this): the tool's value is that it is general.
- Do not market it as a parser, a viewer, or an autonomous agent.

## 8. How far this was checked

**First survey (2026-10-01), read directly:** orcamon's README, `--help`,
`PLAN_ORCAMON.md`; MolTUI's `image_renderer.py` and `app.py` (the rendering
pipeline), and orcamon's `tui/raster.py`, `tui/geometry_text.py` and
`tui/geometry_render.py`; READMEs of MonitorOLive, MolTUI, OPI,
dft-skills-market, dft-autopilot-mcp, DELFIN (plus the head of
`result_critic.py`), and `ORCA_tools`' README and function list; CCWatcher's
project page; the Hello-QM NEB-TS skill page; the ORCA MCP server page.

**Second survey (2026-10-02), read directly:** orcamon's README, `SKILL.md`,
`PLAN_ORCAMON.md`, `PLAN_ORCAMON_STEER.md` and the commit log since the first
survey; the READMEs of chemtoolsmcp, MolTUI (again), DELFIN (again), ALKYL and
aimat-lab/agent-skills; the arXiv abstract pages of El Agente Quntur, the Dral
et al. review and MoleCode; the UCSF ChimeraX-with-Claude page.

**Third survey (2026-10-25), read directly:** orcamon's README, `--help`,
`SKILL.md`, `reaction.md`, ADR 0017, `docs/skill-evals/hit_rate.md`, the flag
codes in `core/status.py` and the commit log since `40e9097`; El Agente
Quntur's main text on arXiv (the first 100,000 characters and the Claude Code
baseline sections; the last part, with the appendix, was not read); the
READMEs of TS-tools and autodE; autodE issues #340 and #259 as search
summaries.

**Fourth survey (2026-10-30), read directly:** orcamon's `LANDSCAPE.md`,
ADR 0020, and issues #285 and #286; ReactionAtlas's arXiv HTML (abstract,
results and methods); the KinBot README; the SCM Reaction Discovery product
page. Chemoton's abstracts, RMG's documentation, AutoMeKin's abstracts and
the Savoie papers were seen only as search results, so their rows claim only
what those summaries say.

**Seen only as search results or repository descriptions:** cclib's ORCA
parser (code-search hit), ChemParse, orca_parser, ORCAParser, nomad-parser-orca,
the radi0sus plotters, catgo-LRG, QMatSuite, chemsmart, AiiDA-ORCA,
SCFMonitor, WebMO, Chemcraft, every Slurm TUI, vimol, timol, asciiMol,
ProteinView, PyMOL-MCP, Molecule-MCP, Rowan MCP (tool listings, third survey),
QCViz-MCP, AtomisticSkills, ChemGraph, El Agente Q, El Agente Estructural,
MolecularCanvas, aRST (the ChemRxiv page refused the fetch), SCINE Chemoton
and its papers, YARP, Schrödinger AutoTS, FIRECODE and TSCoDe, FASTCAR, the
Digital Discovery bimolecular TS paper, TSBench, the multireference agent
benchmark, and the false-success, deterministic-gate and
pre-action-verification papers. Claims about these are limited to what their
descriptions and abstracts say. The PyPI pages of MonitorOLive and vimol did
not load in the second survey.

**Not examined:** source code of any competitor beyond the files named above;
the running output of MolTUI or any other tool, so no visual comparison has
been made; any reaction engine run on the same reaction as `reaction.md` or
`explore`, including Chemoton, KinBot and ReactionAtlas; `explore` itself, not
implemented at `7c8caf9`; Quntur's appendix (its tasks and rubrics); whether
aRST's package is public;
Rowan's own documentation; OPI's `grepper` and whether it covers live or
truncated logs; whether AtomFlow is open source; whether the ChimeraX or
PyMOL MCPs can read the person's selection (only that their documentation does
not say so); ORCA 6.1's own workflow features beyond DOCKER and NEB-TS;
GitLab, Codeberg and institutional repositories; private lab scripts; the
ORCA forum; Q-Chem, Psi4 and Turbomole ecosystems.

Corrections so far: MolTUI **does** support normal modes and trajectories
(first-pass search summaries said otherwise), and it does **not** read ORCA
`.out` logs (open in the first survey, settled by its README in the second).
autodE was a "neighbour" in the first two surveys and is a competitor in the
third, because orcamon changed, not autodE. El Agente Quntur's source is
non-public (open in the second survey, settled by its paper in the third).
The second survey's status list included `stalled?`, which the README no
longer has. GitHub keyword search is a poor test of absence, since "orca"
matches many unrelated projects.

## 9. Repeating the survey

Re-run before a release, a README claim, or a thesis statement.

```bash
# repositories by name and topic
gh search repos "orca-parser" --sort stars --limit 20
gh search repos "orca-output" --sort stars --limit 20
gh search repos --topic=orca-quantum-chemistry --limit 20
gh search repos --topic=computational-chemistry --topic=mcp --limit 20
gh search repos --topic=computational-chemistry --topic=claude-code --limit 20
gh search repos --topic=agent-skills chemistry --limit 20
gh search repos "transition state" --topic=computational-chemistry --sort stars --limit 20
gh search repos "moltui"

# the reaction engines
gh repo view duartegroup/autodE --json stargazerCount,pushedAt,latestRelease
gh repo view chimie-paristech-CTM/TS-tools --json stargazerCount,pushedAt

# the mechanism and network engines (fourth survey)
gh repo view zadorlab/KinBot --json stargazerCount,pushedAt,latestRelease
gh repo view ReactionMechanismGenerator/RMG-Py --json stargazerCount,pushedAt
gh repo view emartineznunez/AutoMeKin --json stargazerCount,pushedAt
gh repo view mx-e/reaction-atlas --json stargazerCount,pushedAt
curl -s "https://export.arxiv.org/api/query?search_query=all:%22reaction%20network%22+AND+all:transition&sortBy=submittedDate&sortOrder=descending&max_results=20"

# ORCA output markers in code (surfaces parsers and tools that read logs)
gh api -X GET search/code -f q='ORCA TERMINATED NORMALLY language:Python' -f per_page=30
gh api -X GET search/code -f q='HURRAY THE OPTIMIZATION HAS CONVERGED' -f per_page=30
gh api -X GET search/code -f q='orca_tools' -f per_page=30

# the name
curl -s -o /dev/null -w "%{http_code}\n" https://pypi.org/pypi/orcamon/json
```

Web searches worth repeating: "MCP server quantum chemistry ORCA", "Claude
Code skills computational chemistry ORCA", "terminal molecular viewer kitty",
"LLM agent quantum chemistry ORCA", "automated transition state search
bimolecular xtb", "automated mechanism generation", "reaction network
exploration", "ab origine reaction discovery", "nanoreactor reaction
discovery", "KinBot", "ReactionAtlas", "El Agente", and the latest review of
agents in computational chemistry. Searches for ORCA's own features collide
with unrelated products ("ORCA" with Orca Security, "NEB" with New England
Biolabs, "DOCKER" with Docker); search the FACCTs manual directly instead.

Things worth checking by hand each time: whether OPI or MolTUI gained a
monitoring, status or agent feature; whether any tool offers `wait`, exit
codes or a JSON status for a **running** ORCA job; whether a molecule viewer
lets an agent read the person's selection; whether `dft-skills-market`,
DELFIN or chemtoolsmcp split out a standalone checker; whether El Agente
Quntur was released or its cloud platform opened; whether aRST's code was
published; whether TS-tools gained ORCA; and whether any reaction engine
added a person-in-the-loop gate. Since the fourth survey, also: whether
Chemoton, KinBot or ReactionAtlas gained a separate cheap screen tier or an
ORCA-native per-pair mode; whether ReactionAtlas' code outgrew its "companion
code" extraction; and whether SCM's Reaction Discovery remains commercial.
