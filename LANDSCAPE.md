# orcamon in its ecosystem

Where orcamon sits among the tools around ORCA and computational chemistry,
what it does that nothing else was found to do, what it should stop trying to
win, and what that implies for development. First written 2026-10-01 against
orcamon 0.1.0; **revised 2026-10-02** against `master` at `40e9097` (still
0.1.0), after the shared view, geometry edits, drafts, `run`/`stop` and remote
roots went in, with a second survey made the same day.

This document is a **development aid**, not marketing. Section 8 says exactly
how far each claim was checked, and section 9 says how to repeat the survey.
Star counts and dates are as of the survey day and will drift.

## 1. Summary

- **orcamon is no longer only a monitor.** Since the first survey it gained
  the shared view (`view`, `focus`, atom picking), guarded geometry changes
  (`edit`, `--draft`, `check`, `connectivity`), `run` and `stop`, and remote
  roots over ssh. Its identity is now **the place where a person and an
  agent work on ORCA jobs together, with deterministic guardrails**. The
  README still leads with "watch and query", which undersells it.
- **The shared view is now the most distinctive feature.** The person picks
  atoms in the TUI, the agent reads exactly which geometry and atoms they
  mean, and the agent's draft appears on the person's screen. No tool found
  does this for a quantum-chemistry job. The nearest neighbours are agent
  control of ChimeraX and PyMOL (the agent drives; reading the person's
  selection is not documented) and research prototypes for molecular graphs
  (AtomChat), none tied to a running calculation.
- **The guardrails are the second asset.** "Finished" is not "good", and the
  flags say so; `connectivity` names a bond nobody asked for; `edit` refuses
  ring bonds and new contacts; `check` runs before `run`; the skill forbids
  hand-computed coordinates. This is the "deterministic gate" the 2026 agent
  literature recommends against silent false success, built for ORCA's
  particular traps.
- **Live-log triage with a stable machine interface still holds** as a core
  no one else has: a status model for unfinished output, `--json`, exit
  codes and `wait`.
- **The niche is real but narrow**: ORCA users (80,000+ registered), in a
  terminal, beside an agent. Agent tooling for computational chemistry has
  grown fast (about 50 systems by August 2026), and almost all of it
  addresses *starting* a calculation, not the hours while it runs or the
  decision after it. orcamon has one user today.
- **Not differentiators:** the molecule viewer (MolTUI is ahead on everything
  except live jobs and QM/MM layers), parsing finished jobs (OPI, cclib),
  input generation (several MCP servers and skills), workflow platforms
  (DELFIN, El Agente, AiiDA).
- **The strategic bet fits where the field is heading.** Dral et al. expect
  generalist agents to make specialised agent frameworks unnecessary. If so,
  deterministic domain tools that a generalist agent calls are the layer
  that lasts, and that is the layer orcamon occupies.

## 2. What orcamon is, in one table

Taken from `README.md` and `orcamon --help` at `40e9097`.

| Aspect | orcamon |
|---|---|
| Input | The live or finished `.out` (plus the `.inp`), read from a directory tree, local or `HOST:PATH` |
| Read commands | `ls`, `show`, `conv`, `energies`, `geom`, `measure`, `freqs`, `input`, `errors`, `tail`, `wait`, `snapshot`, `connectivity`; every command has `--json` (`schema: 1`) and meaningful exit codes (0/1/2/4/130) |
| Status model | `not run`, `queued`, `failed`, `finished`, `stalled?`, `running`, `quiet`, `stopped`, plus attention flags such as `opt_not_converged`, `scan_incomplete`, `irc_not_converged`, `ts_hessian`, `ts_imaginary`, `minimum_imaginary`, `qm2_errors` |
| Liveness | `process` (the process table), `slurm` (`squeue --me`, matched by working directory), `mtime` (copied trees); it never claims a job is dead from mtime alone |
| Job kinds | Opt, OptTS, frequencies, relaxed scans, IRC, NEB, QM/QM2 multilayer (energy of the QM/QM2 total, not the QM1 region) |
| Shared view | The TUI publishes what it shows (job, geometry, picked atoms, measurement) under `$XDG_STATE_HOME/orcamon`; `orcamon view` reads it; `orcamon focus` makes the TUI show a job, geometry, atoms or mode, and `b` goes back. Files only: no daemon, socket or multiplexer coupling |
| Changing a geometry | `edit` rotates a bond or sets a distance, angle or dihedral, refusing ring bonds, unbonded atoms and new contacts; `--draft` writes a new checked job beside the old one and shows it in the TUI; the TUI previews the same edits with `e`, `+`/`-` and writes them with `w` |
| Checks | `check` (electron count against multiplicity, every atom number the input uses, CPUs and memory, an output a run would overwrite); `connectivity` (bonds formed and broken by a run) |
| Running | `run` starts ORCA locally after the checks, detached, refusing on a cluster login node; `stop` ends one job's process tree; neither submits to or cancels from a queue |
| Remote | `HOST:PATH` on every read command and the TUI: a mirror of only the files orcamon reads, synced by a short standard-library script over the person's own ssh, nothing installed remotely; write commands refuse on a remote root |
| Human tier | Textual TUI over ssh: every job live, convergence charts, geometry (pixel via herdr or Kitty graphics, braille text elsewhere), normal-mode animation, notifications (bell, OSC 9/777, `--on-event` hook) |
| Agent tier | Standard-library-only core; shipped skill (`orcamon skill install`, `--check` detects staleness), whose command reference is generated from argparse and whose examples are run by the tests |
| Install | From a clone: `uv tool install` / `pipx`; extras `tui`, `images`, `procs`; Python 3.10+. Not on PyPI |
| Not in scope | Choosing methods or basis sets, planning workflows, queue submission (today), property JSON, orbitals, spectra, a web UI, an MCP server |

## 3. The ecosystem, by what each tool is for

### 3.1 Live monitoring of ORCA output

| Tool | What it is | Evidence | Relation to orcamon |
|---|---|---|---|
| [MonitorOLive](https://github.com/AzuleneG/MonitorOLive) | Python module; plots SCF, Opt/OptTS and NEB-TS convergence in gnuplot windows, writes CSV, splits an `.out` by cycle or frequency block | README read; MIT, created 2026-08-04, 0 stars | Nearest direct competitor in intent. One file at a time, needs gnuplot, no status model, no JSON, no multi-job view. |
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
| [ORCA MCP server](https://github.com/PhelanShao/orca-mcp-server) | `generate_input_file`, `validate_input_syntax`, `suggest_keywords` | No | Description read; 19 stars |
| [AI4S-agent-tools `ORCA_tools`](https://github.com/deepmodeling/AI4S-agent-tools/tree/main/servers/ORCA_tools) | MCP server with two tools: run a calculation in a temp directory and return file paths; retrieve content from an output | No | README and tool list read |
| [chemtoolsmcp](https://github.com/charliecpeterson/chemtoolsmcp) | MCP server with 323 tools over NWChem, OpenMolcas, DIRAC, GRASP, QE, QMCPACK; ORCA "experimental" via shared parsers. Parses, drafts inputs, plans recovery from failed runs, submits to Slurm with approval-gated launch. No TUI, no geometry editing | Through its own execution handles | README read; 1 star |
| [Rowan MCP](https://mcpservers.org/servers/k-yenko/rowan-mcp) | Agent access to Rowan's cloud calculations | Rowan's own jobs | Search summary only |
| [dft-skills-market](https://github.com/sylcliff/dft-skills-market) | Prompt-level skills for ORCA/VASP/QE/Gaussian/CP2K: input generation, `output-parse`, `error-diagnosis`, Slurm templates | No (guidance, not a tool) | README read; 8 stars, created 2026-05 |
| [ALKYL](https://github.com/Kdevos12/ALKYL) | Claude Code plugin; a `qm-dft` skill writes ORCA 6.0 inputs and a script parses finished outputs (energy, frequencies, thermochemistry); py3Dmol for viewing | No | README read; 6 stars |
| [AtomisticSkills](https://github.com/learningmatter-mit/AtomisticSkills/blob/main/.agents/skills/chem-dft-orca-singlepoint/SKILL.md) | MIT skill collection (2026-05) including an ORCA single-point skill | No | Search result only |
| [aimat-lab/agent-skills](https://github.com/aimat-lab/agent-skills) | xtb, MD, GNN and `autoslurm` skills; no ORCA | Slurm queue only | README read; 1 star |
| [DELFIN](https://github.com/ComPlat/DELFIN) | AI-orchestrated platform: SMILES in, properties out. Dashboard job-status tab, automatic ORCA error recovery from the last checkpoint, geometry sanity and topology checks, a read-only **correctness critic** (saddle points, spin contamination, unconverged SCF, wrong TS imaginary-mode count); variant selection left to the person | Inside its own workflow | README and `result_critic.py` header read; 9 stars, 4,400+ commits |
| [catgo-LRG](https://github.com/Hello-QM/catgo-LRG) | Tauri/Svelte workbench with an AI assistant, workflow DAG and HPC submission, driving VASP, ORCA, CP2K and others; 205 stars | Inside its own platform | Description only |
| [Hello-QM ORCA skills](https://www.skillsdirectory.com/skills/hello-qm-neb-ts) | Claude Code skills routing to opt, NEB-TS and freq workflows; status comes from the CatGo engine | Via CatGo | Page read |
| [dft-autopilot-mcp](https://github.com/The66user/dft-autopilot-mcp) | MCP for QE/VASP/Gaussian over Slurm; `check_job_status`, `download_job_results` | Queue state only; no ORCA | README read |
| [El Agente Quntur](https://arxiv.org/abs/2602.04850v1) and [Estructural](https://arxiv.org/abs/2602.04849v1) | Aspuru-Guzik group. Quntur: hierarchical multi-agent "research collaborator" over the full range of ORCA 6.0 calculations. Estructural: agent geometry generation and editing through domain tools and vision-language models | Not stated in the abstracts | Abstracts read; open-source status not stated |
| [ChemGraph](https://arxiv.org/pdf/2506.06363) | Argonne; LLM plus ASE plus ML potentials, SMILES to optimization, vibrations and thermochemistry | Inside its own workflow | Search summary of the paper |

The pattern holds and is sharper than in the first survey: agents are given
ORCA as a tool to **write inputs for and run**, and platforms that embed
monitoring do it privately. The standalone piece that answers "what is this
running job doing", and lets a person and an agent look at it together, is
still missing elsewhere.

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
the geometry on the person's screen.

### 3.7 Workflow engines and automation (neighbours, not competitors)

autodE, pysisyphus, AiiDA ([`aiida-orca`](https://pypi.org/project/aiida-orca),
with a restart work chain and error handlers), quacc, `chemsmart`,
AaronTools, QMatSuite and similar drive ORCA and parse results as part of a
pipeline. They own the job lifecycle, so they do not need an external
monitor; a user running jobs by hand, from a homelab or a shell, does. This is
also who might one day call orcamon.

### 3.8 The literature orcamon's guardrails answer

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

ORCA's output is a rich source of false success: "ORCA TERMINATED NORMALLY"
after MaxIter, several energies per QM/XTB geometry, scan cycles that restart,
imaginary modes from a Hessian recomputed mid-optimization. Search summaries
only for the papers; claims here are limited to their abstracts.

## 4. Where orcamon is distinct

Ranked by how confident the claim is.

1. **A status model for unfinished output**, with liveness from the process
   table or `squeue` and an explicit refusal to call a job dead from mtime
   alone. Still not found anywhere.
2. **A shared view between the person and the agent** over a live job:
   picking by number or click, `view` with ready `measure`/`edit` commands for
   the geometry on screen, `focus` to put a job, geometry, atoms or mode in
   front of the person, drafts shown before they run, `b` to go back. No
   equivalent found for quantum chemistry (section 3.6).
3. **Guardrails as deterministic gates**: flags that say a finished job is
   not good, `connectivity` for bonds a run formed or broke, `edit` that
   refuses ring bonds, unbonded atoms and new contacts and never overwrites a
   file, `check` before `run`, `run` that refuses an already-running job or a
   login node, and a skill that tells the agent not to compute coordinates.
   DELFIN's critic and chemtoolsmcp's approval-gated launch are the nearest,
   both inside larger systems.
4. **A stable, versioned contract**: `--json` with units in key names, a
   `schema` integer, closed flag codes, defined exit codes, and `wait` with a
   timeout under an agent shell's ceiling.
5. **The pitfalls of ORCA's output are handled, and tested**: four energies
   per QM/XTB geometry, the QM/QM2 total rather than the QM1 region, scan
   cycles that restart, IRC and NEB paths (NEB is rewritten every iteration),
   Hessians recomputed mid-optimization labelled rather than flagged,
   imaginary modes counted without a cutoff. This accumulated knowledge is the
   hardest part for a newcomer to copy.
6. **One `JobReport` for both tiers**, so the TUI summary and `orcamon show`
   cannot disagree.
7. **A skill released with the tool**, generated from the parsers, its
   examples executed by the tests, and checked for staleness. Every other
   skill found (ALKYL, AtomisticSkills, dft-skills-market, Hello-QM) is
   hand-written prose.
8. **Remote roots with nothing installed remotely**: the person's own ssh, a
   mirror of only the files read, incremental `.out` transfer. WebMO, DELFIN
   and catgo need a server or platform.
9. **Low-friction install**: a standard-library core, no gnuplot, optional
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
- **Input generation.** Several MCP servers and skills do it. orcamon writes
  inputs only as copies of an existing job with a changed geometry, which is
  a different and narrower thing.
- **Running jobs as such.** Platforms and MCP servers run calculations;
  orcamon's `run` matters only because of the checks in front of it.

### 5.1 Rendering: MolTUI against orcamon

Read from source (MolTUI `image_renderer.py` and `app.py`; orcamon `tui/raster.py`
and `tui/geometry_text.py`) in the first survey. **Neither was run for this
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

**orcamon has two renderers.** The pixel path (Kitty or herdr graphics,
`raster.py`) is richer than MolTUI's: fog, depth-based silhouette halos,
separate QM and environment layers, a see-through mode, and labels and
distances drawn into the frame. The text path (`geometry_text.py`) is not a
rasteriser: bonds are braille lines, atoms are element letters, with no
shading or occlusion. It is pure Python with no numpy.

| | MolTUI | orcamon |
|---|---|---|
| Look in tmux, mosh, plain terminals | Shaded spheres via braille plus truecolor | Braille bond lines plus letters, flat |
| Needs a graphics protocol for the good picture | No | Yes (Kitty or herdr) |
| Occlusion in the text path | Yes (z-buffer hit mask) | No |
| Specular highlights, adjustable lighting | Yes | Fixed lighting, pixel path only |
| Fog, silhouette halos, see-through | No | Yes, pixel path only |
| QM and environment layers | No | Yes, both paths |
| Picked atoms, shared with an agent | No | Yes, both paths |
| Edit preview | No | Yes |
| Dependencies for the viewer | numpy | Text path none; pixel path numpy and PIL |
| Source of the geometry | A file you open (XYZ, Molden, `.hess`, and others) | The running job's own log |
| Orbitals, periodic cells | Yes | No |

**What this means for orcamon.** The text pane is the weak point, and it is
the one that matters, because ssh and tmux are where orcamon is meant to
run. `raster.render` already produces a z-buffered, lit RGB frame. Two
changes would give a shaded text mode:

1. Expose the hit mask. It is `frame.zbuf != -inf` and stays internal to
   `render` today, which returns only the PIL image.
2. Render a frame at `2*cols` by `4*rows` pixels and reduce it to braille
   cells as MolTUI does: dot mask for the shape, mean colour for the
   foreground.

It would need numpy, so it would sit behind the `images` extra with the
current pure-Python path kept as the standard-library fallback. Fog, halos
and the QM/environment layers would carry over. Open questions that only a
prototype answers:

- **Thin features.** At 2x4 dots per cell, the environment layer's thin
  sticks (0.06 radius against 0.10 for QM bonds) may vanish. MolTUI renders
  at `ssaa=1` in the TUI, so a bond there is a dot or two wide.
- **Labels and rings.** The element letters in today's text pane say which
  atom is which, and picked atoms are ringed and labelled. A braille image
  needs an overlay of label cells, as MolTUI does for atom numbers.
- **Colour depth.** 24-bit colour is assumed. A 256-colour fallback and a
  probe for support would be needed.

## 6. Risks

| Risk | Likelihood and effect | Mitigation |
|---|---|---|
| **Scope drift into a platform** | Real: `run`, `stop`, `edit` and drafts arrived in one day, after the first survey advised against job submission. A platform competes with DELFIN and El Agente and loses. | Write the boundary down (section 7.1) and test new features against it. |
| A competitor wraps cclib/OPI in a JSON CLI | Plausible; small effort for them. Would cover finished jobs only. | Keep the live-state, shared-view and ORCA-quirk lead; keep the contract stable; publish the status model. |
| FACCTs adds monitoring to OPI or ORCA itself | Possible; they are the authority on the format. | Track OPI releases. If they add a status API, consume it instead of competing. |
| A viewer gains an agent channel | MolTUI or a ChimeraX/PyMOL MCP could add "read the selection". | They would still lack the live job, the flags and the guarded edits; keep those ahead. |
| Output format drift in new ORCA versions | Certain over time. orcamon parses text markers. | `python -m orcamon.validate ROOT` over real trees on each new ORCA release; fixtures from ORCA's own output in `test_monitor.py`. |
| The agent side is Claude Code shaped | The skill installs to `.claude/skills`; other agents read skills differently or not at all. | Skills are spreading across agents (opencode already drives orcamon here); add other install targets on request, and a thin MCP wrapper (7.4). |
| The pixel pane leans on herdr or Kitty | Inside tmux, the usual place, the pane is text. | The shaded braille mode (5.1). |
| The tool is known by one user | Real. 0.1.0, not on PyPI, no release. | Publish (7.3). |
| Name collisions | `orcamon` is **not registered on PyPI** (checked 2026-10-01 and 2026-10-02: 404). GitHub has unrelated `orcamonitor` and `orcamonsta` repositories. | Reserve the name when publishing. |

## 7. Development implications

Ordered by expected value, not effort. None is committed; each is a
suggestion for the next planning round.

### 7.1 Say what orcamon is, and where it stops

1. **Write the boundary down**, in the README and `CLAUDE.md`: *orcamon does
   deterministic things to a job directory on behalf of a person and an
   agent. It never chooses the chemistry (method, basis, what to compute
   next) and never plans workflows.* `run`, `stop`, `edit` and drafts are
   inside it; method advice, conformer searches and pipelines are not.
2. **Lead the README with the shared loop**, not "watch and query": the person
   picks two atoms and says "make this 2.1 Å"; the agent runs `view`, then
   `edit --draft`; the draft appears in the TUI; the person approves; `run`,
   `wait`, `connectivity`. Record it as an asciinema cast or GIF. No other
   tool found can show this.

### 7.2 Strengthen the core, and prove it

3. **Measure the guardrail claim.** A small benchmark of synthetic trees with
   traps (MaxIter then normal termination, QM/XTB energies, restarted scan
   cycles, a mid-optimization Hessian, a bond that formed unasked, a wrong
   atom number in an edit), run by an agent with `grep` and by an agent with
   orcamon, scored on false success. It is cheap, matches the literature in
   3.8, and nobody else has this evidence. Keep it outside the test suite,
   which never starts an agent.
4. **Publish the status and flag semantics as a specification**, separate from
   the code: what each status means, which evidence decides it, which flags
   exist and when each fires. The README tables are a start.
5. **Cross-check the finished-job values against an independent parser.** Run
   orcamon and OPI (or cclib) over the same finished outputs and compare final
   energy, convergence and frequencies; test-only, out of the core.
6. **Version coverage.** State which ORCA versions orcamon is tested against,
   and keep sample outputs from 5.x and 6.x in the fixtures. Reading 5.x logs
   on old clusters, which OPI does not, is worth checking rather than
   assuming.
7. **More failure modes.** SCF non-convergence trajectories (oscillation
   versus slow creep), DIIS stalls, disk or memory errors, MPI aborts, jobs
   killed by a walltime. Each needs a real output to test against.

### 7.3 Publishing

8. **The minimum release:** a `LICENSE` file (`pyproject.toml` declares MIT;
   the file is still missing on 2026-10-02), a PyPI release under the
   reserved name, a tagged version, a changelog tied to `schema`, and a
   related-work section in the README taken from sections 3 and 5 here.
9. **Make it citable**: a Zenodo DOI per release (MolTUI has one), and a JOSS
   paper once the benchmark (item 3) exists.

### 7.4 Follow the work to the cluster, and close loops already opened

10. **Write commands on a remote root and queue submission.** `run` refuses
    on a login node and every write command refuses on `HOST:PATH`, but the
    cluster is where most ORCA users run. Submission from a script template
    the person writes (sbatch), with the same checks in front, stays inside
    the boundary; resource planning does not.
11. **A deterministic restart draft.** After `opt_not_converged` the next step
    is nearly always a new job from the last geometry, reading the old
    orbitals (MOREAD) and the last Hessian. Agents get the file plumbing
    wrong; `edit --draft` already does most of it.
12. **Hand over to OPI at the finish.** When a job has finished and ORCA's
    property JSON exists, `show` could report the official values next to
    its own, behind an optional dependency. This narrows the "monitoring
    numbers only" caveat without competing with OPI.
13. **A thin MCP wrapper**, optional and separate from the core, that shells
    out to the existing commands. Lower priority than the skill: the shared
    view assumes an agent with a shell beside the TUI.

### 7.5 Learn from MolTUI, and interoperate instead of competing

14. **Prototype a shaded braille text mode** from the existing rasteriser
    (section 5.1), as a third `--graphics` option, and compare it with the
    current text pane on the same geometry before deciding.
15. **Hand off to MolTUI for rich viewing**: a documented one-line command, or
    a helper that points it at the job's `.hess`, `.gbw` or written XYZ.
16. **Emit what workflow engines can consume.** `show --json` already does;
    document it for autodE/pysisyphus/AiiDA users as a liveness probe for
    jobs they launched.

### 7.6 What not to do

- Do not suggest methods or basis sets, plan workflows, or generate inputs
  from scratch. That is the agent's and the person's job, and the platforms'
  territory.
- Do not add other quantum-chemistry programs. Depth on ORCA's output is the
  moat; breadth is chemtoolsmcp's and cclib's.
- Do not add orbitals, spectra or a web UI.
- Do not import thesis-specific rules (the project memory already records
  this): the tool's value is that it is general.
- Do not market it as a parser or a viewer.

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

**Seen only as search results or repository descriptions:** cclib's ORCA
parser (code-search hit), ChemParse, orca_parser, ORCAParser, nomad-parser-orca,
the radi0sus plotters, catgo-LRG, QMatSuite, chemsmart, AiiDA-ORCA,
SCFMonitor, WebMO, Chemcraft, every Slurm TUI, vimol, timol, asciiMol,
ProteinView, PyMOL-MCP, Molecule-MCP, Rowan MCP, AtomisticSkills, ChemGraph,
El Agente Estructural, MolecularCanvas, and the false-success,
deterministic-gate and pre-action-verification papers. Claims about these are
limited to what their descriptions and abstracts say. The PyPI pages of
MonitorOLive and vimol did not load in the second survey.

**Not examined:** source code of any competitor beyond the files named above;
the running output of MolTUI or any other tool, so no visual comparison has
been made; OPI's `grepper` and whether it covers live or truncated logs;
whether El Agente Quntur or AtomFlow is open source; whether the ChimeraX or
PyMOL MCPs can read the person's selection (only that their documentation does
not say so); GitLab, Codeberg and institutional repositories; private lab
scripts; the ORCA forum; Q-Chem, Psi4 and Turbomole ecosystems.

Corrections so far: MolTUI **does** support normal modes and trajectories
(first-pass search summaries said otherwise), and it does **not** read ORCA
`.out` logs (open in the first survey, settled by its README in the second).
GitHub keyword search is a poor test of absence, since "orca" matches many
unrelated projects.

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
gh search repos "moltui"

# ORCA output markers in code (surfaces parsers and tools that read logs)
gh api -X GET search/code -f q='ORCA TERMINATED NORMALLY language:Python' -f per_page=30
gh api -X GET search/code -f q='HURRAY THE OPTIMIZATION HAS CONVERGED' -f per_page=30
gh api -X GET search/code -f q='orca_tools' -f per_page=30

# the name
curl -s -o /dev/null -w "%{http_code}\n" https://pypi.org/pypi/orcamon/json
```

Web searches worth repeating: "MCP server quantum chemistry ORCA", "Claude
Code skills computational chemistry ORCA", "terminal molecular viewer kitty",
"LLM agent quantum chemistry ORCA", and the latest review of agents in
computational chemistry.

Things worth checking by hand each time: whether OPI or MolTUI gained a
monitoring, status or agent feature; whether any tool offers `wait`, exit
codes or a JSON status for a **running** ORCA job; whether a molecule viewer
lets an agent read the person's selection; whether `dft-skills-market`,
DELFIN or chemtoolsmcp split out a standalone checker; and whether El Agente
was released.
