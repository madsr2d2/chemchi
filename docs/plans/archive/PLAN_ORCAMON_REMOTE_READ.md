# orcamon — watch jobs on another machine over ssh (RR1–RR5)

**Written:** 2026-10-02. **Verified against:** `master` at `b4a1688` (orcamon's own repository, `~/dev/orcamon`, just split out of the thesis repository). The sync below was prototyped against this commit: a helper of the shape in § Facts, run through a stand-in ssh on this machine, mirrored a real 21 GB ORCA tree's 588 job files and `orcamon ls --liveness mtime` on the mirror matched the tree for all 80 jobs.
**Branch:** `master` (the agents commit straight to `master`).
**Progress file:** `docs/plans/PLAN_ORCAMON_REMOTE_READ_PROGRESS.md` (template at the end).

Today orcamon runs on the machine that holds the jobs, so a person who wants the TUI and an agent beside it has to run both on a cluster's login node, where long-running processes, constant filesystem polling, outbound API traffic and API keys are all unwelcome. This plan lets both run on the person's own machine (a laptop) and watch a directory on another machine: `orcamon tui HOST:PATH` and `orcamon --root HOST:PATH <command>`. orcamon keeps a local MIRROR of only the files it reads (`.inp`, `.out`, small `.xyz`), brings it up to date over the person's own ssh by sending only what was appended since the last sync, and then runs its unchanged parser, TUI and commands on the mirror. Nothing is installed on the remote machine: each sync sends a small standard-library Python script over ssh, which lists the tree, reads the new bytes, asks SLURM and the process table what is running, and exits. A remote root is an OPTION beside the local one, never a replacement (D15): running orcamon and the agent on the machine that holds the jobs stays the default and stays unchanged, because it is the only setup in which the agent keeps working while the person's own machine is closed. This is step 1 of three and is READ-ONLY: editing, checking, starting and stopping jobs on a remote root are refused here and come in later plans. **The goal a deviation must still meet:** every read command and the TUI give the same answers on `HOST:PATH` as on the same directory locally (paths and ages aside); nothing runs on the remote machine except one short-lived script per sync; no test contacts a real host; and every existing command, key, output and JSON document behaves as before on a local root.

## Execution

The opencode orchestrator runs this plan. These are this project's rules; the loop itself belongs to the agents and is not repeated here.

### Verification commands

| What | Working directory | Command | Expected now | Time |
|---|---|---|---|---|
| parser and renderer tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_remote/xdg XDG_STATE_HOME=/tmp/orcamon_remote/state .venv/bin/python tests/test_monitor.py` | 266 `pass` lines, last line `0 failure(s)` | ~1 s |
| CLI, TUI and skill tests | `/home/madsr2d2/dev/orcamon` | `HERDR_ENV=0 XDG_CACHE_HOME=/tmp/orcamon_remote/xdg XDG_STATE_HOME=/tmp/orcamon_remote/state .venv/bin/python tests/test_orcamon.py` | 302 `pass` lines, last line `0 failure(s)` | ~35 s; give the bash call a timeout of at least 180000 ms |

Count `pass` lines by piping either command into `grep -c '^  pass'`. Each task states the counts it must end at. Every task runs both commands.

Each test file runs its tests from an explicit list in `if __name__ == "__main__":` at the bottom. A new test function that is not added to that list never runs.

### Stop conditions

Stop and report NEEDS_USER (implementer) or BLOCK (reviewer) when:
- a hand-derived expected value in this plan does not hold after the change is implemented as written (report the measured value; do not change the expected value or the design to make it pass);
- any existing test fails and the fix would mean changing that test's assertion, expected value or tolerance;
- a task would need to contact a real host, or the network, to be verified;
- a test leaves a fake-ORCA process running after it ends (report the pids);
- the working tree has changes not made by this plan's tasks.

A different name or path for the same thing is not a stop: adapt, and report it as a deviation.

### Never

- **Never contact a real host.** No `ssh` to any machine, `localhost` included: every test and manual command sets `ORCAMON_SSH` to the stand-in ssh of § Facts. No network access at all.
- **Never touch `/home/madsr2d2/masterThesis`** except to READ `computational/` in RR4's one manual comparison: never write there, never run `orcamon skill install` against it, never commit there.
- **Never start the real ORCA.** Tests start only the fake ORCA (`_fake_orca` in `tests/test_orcamon.py`), and every test stops what it started in a `finally` with `runner.stop_tree(pids, 1.0)`.
- Never let a test or a manual command read or write the person's own state or cache: tests set `XDG_CACHE_HOME`; every manual `orcamon` command sets `XDG_CACHE_HOME=/tmp/orcamon_remote/xdg` and `XDG_STATE_HOME=/tmp/orcamon_remote/state`.
- Never `git add -A`, `git add .` or `git commit -a`; stage the files the task lists, by path.
- Never push.
- Never change an existing test's assertion, expected value or tolerance.
- Never add a dependency. `core` and `cli` import only the standard library at module level (`test_the_core_needs_only_the_standard_library` imports every `orcamon.core` and `orcamon.cli` module with the TUI's dependencies refused).
- Never import anything but the standard library in `src/orcamon/core/remote_helper.py`, and never use a construct newer than Python 3.6 there (§ Conventions lists them).
- Never put a project's paths, job names, host names or chemistry into orcamon's package code or its shipped skill.
- Never change the key set of an existing `--json` document, `REPORT_SCHEMA` or `steer.STEER_SCHEMA`.
- Never add a fenced code block containing an `orcamon …` line to `src/orcamon/SKILL.md`: `test_the_skill_examples_run` executes every such line. Mention commands in prose, in backticks.
- Never change the help text of `--root` (D13): changing it would change every `--help` block in the README.

## Scope

**In scope:** the remote helper script (`core/remote_helper.py`); the mirror, its sync and ssh handling (`core/remote.py`); liveness from the remote machine; `--root HOST:PATH` and mirror paths for every read command, `wait` included; `orcamon connect`; the TUI on a remote root; README and skill; tests with a stand-in ssh.
**Out of scope:** see § Out of scope.

## Decisions

| # | Decision | By, date |
|---|---|---|
| D1 | The person's machine keeps a local MIRROR of the files orcamon reads and runs the unchanged parser, TUI and commands on it. Not parsing on the remote and sending JSON: the TUI draws plots, geometry, modes and paths from the full parsed job, which no JSON document carries. | user, 2026-10-02 |
| D2 | Nothing is installed on the remote machine. Each sync runs `<python> -c '<BOOT>'` there through ssh, and sends on its stdin the helper's source (`core/remote_helper.py`) and then the request. `<python>` is `$ORCAMON_REMOTE_PYTHON`, else `python3`; the helper runs on Python 3.6 or newer and imports only the standard library. | planner, 2026-10-02 |
| D3 | What is mirrored: in every directory under the remote root (hidden directories not entered) that holds at least one `<stem>.inp` which is not ORCA's own generated input (`discovery._GENERATED_INP_RE`): each such `<stem>.inp`, `<stem>.out` where it exists, and every `*.xyz` of at most 64 MiB. Always the WHOLE remote root: `--exclude` filters the mirror locally as it filters a local tree, and never changes what is mirrored (two callers with different `--exclude` would otherwise delete each other's files). | planner, 2026-10-02 |
| D4 | Transfer: a `.out` is sent from the mirrored length onwards while its inode is unchanged and it has not shrunk, and from 0 otherwise (a re-run); any other file is sent whole when its (inode, size, mtime_ns) changed. Bytes are zlib-compressed at level 1 (3.0x on ORCA output at 189 MB/s, against 3.7x at 49 MB/s for level 6 — the remote's CPU matters more than the bytes). One ssh call sends at most 64 MiB of file bytes; the client repeats calls until the mirror is complete. | planner, 2026-10-02 |
| D5 | ssh is the person's own `ssh` (`$ORCAMON_SSH` overrides the program, for tests), always with `-o ControlMaster=auto -o ControlPath=<state_dir>/ssh/%C -o ControlPersist=30m -o ServerAliveInterval=30`. A call no person is watching adds `-o BatchMode=yes -o ConnectTimeout=15`, so it fails instead of waiting at a prompt. `orcamon connect HOST` and the TUI's start open the shared connection in the foreground, where a password or a second factor can be typed; later calls reuse it. | planner, 2026-10-02 |
| D6 | A mirror lives at `<cache_dir>/remote/<host>/<name>-<sha8>` (`cache.cache_dir()`; `<name>` the remote path's last component, `home` when empty; `<sha8>` the first 8 hex digits of the SHA-1 of the remote path as given; `<host>` and `<name>` with every character outside `A-Za-z0-9._-` replaced by `_`), with a `.orcamon-remote.json` marker at its root. A path inside a mirror is a handle: any command given one works on that mirror as on `--root HOST:PATH`, so the paths `orcamon view` prints for a remote TUI work in every command. JSON key sets are unchanged; on a remote root, `root` and `path` VALUES are mirror paths. | planner, 2026-10-02 |
| D7 | Freshness: a one-shot command syncs first unless the mirror was synced completely less than 10 s ago (`remote.FRESH_S`); `wait` syncs on every poll; the TUI syncs every 15 s (`REMOTE_SYNC_S`) and on `r`. Syncs of one mirror never overlap: each holds an exclusive `fcntl.flock` on `<mirror>/.orcamon-remote.lock`. | planner, 2026-10-02 |
| D8 | Liveness on a remote root comes from the remote machine. The helper reports `squeue --noheader --user <user> --format=%i\|%T\|%Z\|%S` (when `squeue` is on its PATH) and its own `orca`/`orca_*` processes from `/proc`; the client maps their directories into the mirror. `auto` is `slurm` when the remote has `squeue`, `process` otherwise; `mtime` reads the mirror's files, whose mtimes are the remote mtimes moved by the measured clock offset. Remote times (process and job starts, mtimes) are converted with that offset. | planner, 2026-10-02 |
| D9 | Step 1 is read-only: `edit`, `check`, `run` and `stop` refuse on a remote root (exit 2). `check` is in the list because its nprocs and memory warnings measure THIS machine. Remote edit and check are step 2; submitting through SLURM is step 3. | user, 2026-10-02 |
| D10 | A remote failure (ssh, missing Python, an unreadable answer, a missing directory) exits 2 with a message saying what to do. No new exit code. | planner, 2026-10-02 |
| D11 | This plan installs the skill nowhere: `src/orcamon/SKILL.md` changes, and the person refreshes installed copies themselves. | planner, 2026-10-02 |
| D12 | The check against a real host is the person's, after the run; no task contacts one. | user, 2026-10-02 |
| D13 | `--root`'s help text stays as it is; `HOST:PATH` is documented in the CLI module docstring (the top `--help`), the `tui` ROOT argument's help, the README and the skill. | planner, 2026-10-02 |
| D14 | Commits go straight to `master`, one per task. | user, 2026-10-02 |
| D15 | Remote roots are optional and additive: a root that is not `HOST:PATH` and not inside a mirror takes exactly today's code path, and nothing defaults to a remote root. The choice is WHERE THE AGENT SHOULD LIVE, which is wherever orcamon runs: on the machine with the jobs when that machine is always on and allowed to run it (a homelab or workstation, reached from a laptop over ssh — the agent keeps working with the laptop closed); on another always-on machine with `HOST:PATH` when the job machine is a shared cluster that should run nothing extra; on the laptop with `HOST:PATH` when the agent need only work while the person does. The jobs themselves never depend on the laptop in any setup. | user, 2026-10-02 |

## Facts (verified 2026-10-02)

**Environment.** `/home/madsr2d2/dev/orcamon/.venv/bin/python` is Python 3.12.3; orcamon is installed editable in it (`-e '.[tui,images]'`). `git status --porcelain` is empty at `b4a1688`. Baseline: `tests/test_monitor.py` 266 pass (~1 s), `tests/test_orcamon.py` 302 pass (32 s), both `0 failure(s)`. This machine has SLURM installed (`/usr/bin/squeue`), so a test that wants "no squeue on the remote" must set `PATH` to an empty directory for the helper. `ssh localhost` fails here (`Host key verification failed`); no test may use it. README `--help` blocks are pasted at `COLUMNS=90`.

**The code** (at `b4a1688`, paths under `src/orcamon/`).
- `cli/__init__.py`:
  - `main(argv)` parses, then calls `args.func(args)` inside `try: … except KeyboardInterrupt` (exit 130) / `except BrokenPipeError`.
  - `_common(parser, suppress)` adds `--root` (default `$ORCAMON_ROOT` or `.`), `--liveness` (choices `("auto", *liveness.PROBES)`), `--quiet-after`, `--no-cache`. `add(name, help_, example, func)` registers a subcommand; `args.command` is its name.
  - `tui` has the positional `tui_root` (`nargs="?"`, help `"directory to watch (default: --root)"`). The module docstring is the top `--help` text.
  - A first positional word that is not a command makes the line a TUI call, so `orcamon cluster:jobs` already parses as `tui` with `tui_root="cluster:jobs"`.
- `cli/commands.py`:
  - Helpers: `_error(message)` (prints `orcamon: <message>` to stderr, returns 2); `_probe(args)` (`make_probe(args.liveness, quiet_after=args.quiet_after)`); `_root(args)` (`Path(args.root).expanduser()`); `_with_job` (resolves `args.job`, exit 2 on a `ResolveError`, maps `UsageError` to `_error`).
  - `cmd_ls` calls `discover(root, args.exclude)` and `probe.snapshot(...)`, and prints `{"root": str(root.resolve()), "jobs": [...]}` with `--json`.
  - `cmd_wait(args)` builds `jobs` once, and its inner `poll()` calls `probe.snapshot(...)` and then `job.refresh(...)` for each job, every `--interval` seconds (default 15).
  - `cmd_tui(args)` refuses without a terminal, imports `..tui.app.run`, and calls `run(root, args)` with `root = Path(args.tui_root if args.tui_root else args.root).expanduser()`.
  - `cmd_view` prints a first line `f"TUI pid {doc['pid']} on {doc['host']}, watching {doc['root']}, last change {format_age(age)} ago"`.
- `core/discovery.py`: `_GENERATED_INP_RE = re.compile(r"(?:_D\d+)?\.scfgrad\.inp$")`; `discover(root, exclude)` skips hidden directories and keeps a `<stem>.inp` only when `looks_like_orca_input`.
- `core/cache.py`: `cache_dir()` is `$XDG_CACHE_HOME/orcamon` (or `~/.cache/orcamon`). `core/steer.py`: `state_dir()` is `$XDG_STATE_HOME/orcamon`; `write_json(path, doc)` writes atomically; `view_path()` and `current_view()` (the newest live view on this host).
- `core/parser.py`: `update_job` resets a job's state when its `.out` shrank or its inode changed, and otherwise reads only appended complete lines. So an append keeps the parse going, and a file replaced with `os.replace` restarts it.
- `core/liveness.py`:
  - `Liveness(alive, source, since=None, queued=False, sched_id=None, note=None, stems=None)`; `is_orca_process(name)`; `input_stem(args)`.
  - `running_orca_cwds()` and `running_orca_stems()` both read `_orca_entries()`, a list of `(name, cwd, started, args)`.
  - `class SlurmProbe(LivenessProbe)`: `entries()` (a classmethod returning `(job id, STATE, workdir Path, start epoch or None)`); `snapshot(job_dirs)`; `_job_dirs_under(workdir)` (a classmethod, cached by the local `squeue` answer's time); `default(job_dir)`.
  - `snapshot` ends with the block that starts `stems = running_orca_stems()` and then `for cwd, started in running_orca_cwds().items():`.
  - `ProcessProbe.default` returns `Liveness(False, "process")`. `MtimeProbe` reads only the output's age.
  - `make_probe(mode, quiet_after)` makes the probe; `PROBES` maps names to classes (tests register `"test"`).
- `core/status.py`: `Status` values `not run`, `queued`, `failed`, `finished`, `stalled?`, `running`, `quiet`, `stopped`.
- `tui/app.py`:
  - `REFRESH_SECONDS = 3.0` and `REDISCOVER_SECONDS = 30.0`. `MonitorApp.__init__(self, root, liveness="auto", quiet_after=QUIET_AFTER_S, exclude=(), use_cache=True, graphics="text", graphics_note=None, notify_mode="all", on_event=None)` sets `self.probe = make_probe(liveness, quiet_after=quiet_after)`.
  - `on_mount` discovers jobs, builds the table, calls `self.refresh_all()` and `self.set_interval(REFRESH_SECONDS, self.refresh_all)`.
  - `_scan` is `@work(thread=True, exclusive=True)` and rediscovers when `self._force_discover` is set. `action_refresh_now` sets `_force_discover` and refreshes.
  - The screen has a Textual `Header`, which shows `self.sub_title`. `run(root, args)` builds the `MonitorApp` from `args`.

**Tests** (`tests/test_orcamon.py`):
- Helpers:
  - `check(label, ok, detail="")`;
  - `_orcamon(argv) -> (code, stdout, stderr)`, in-process;
  - `_json(argv)`;
  - `_tree(base) -> {name: dir}`, which writes the synthetic tree;
  - `_Tree`, a context manager: tree at `<tmp>/tree`, `XDG_CACHE_HOME=<tmp>/cache`, `ORCAMON_ROOT` popped, `COLUMNS=120`, the `"test"` probe registered;
  - `_fake_orca(directory) -> Path`.
- `runner.start_orca(orca, job_dir, stem, settle) -> (pid, code, tail)` creates `<stem>.out` with mode `"x"`; `runner.stop_tree(pids, grace)`.
- The fake ORCA's first line is `#!/usr/bin/env python3`, so it needs `PATH` to find `python3` when it STARTS.
- `test_monitor.SYNTHETIC_OUTPUT` is a scan output. `_tree` writes `scan_running/job.out` as `SYNTHETIC_OUTPUT.split("VIBRATIONAL FREQUENCIES")[0]`; appending the rest of `SYNTHETIC_OUTPUT` makes `show scan_running` say `finished` (measured).
- The `__main__` list ends `… test_stop_ends_the_whole_run, test_slurm_names_what_the_login_node_cannot_see, test_squeue_lines_parse, test_liveness_names_the_job_not_only_the_directory, test_the_skill_names_every_command, …`. New tests go right after `test_liveness_names_the_job_not_only_the_directory`, in task order.

**The synthetic tree** (measured). `_tree` writes 20 files; the mirror holds 18 of them, 15,019 bytes in all, the largest 3,057, all under `tree/`:
- `B97-3c_XTB /pair/freq.inp`, `B97-3c_XTB /pair/opt.inp`, `B97-3c_XTB /pair/opt.out`;
- `broken/job.inp`, `broken/job.out`;
- `not_yet/job.inp`;
- `opt_done/job.inp`, `opt_done/job.out`;
- `opt_maxiter/job.inp`, `opt_maxiter/job.out`;
- `scan_done/job.inp`, `scan_done/job.out`;
- `scan_profile/job.inp`, `scan_profile/job.out`;
- `scan_running/job.inp`, `scan_running/job.out`;
- `ts/final/job.inp`, `ts/final/job.out`.

It does not hold `opt_done/job.scfgrad.inp` and `opt_done/job_D00001.scfgrad.inp`. Its 10 job labels are `B97-3c_XTB /pair/freq`, `B97-3c_XTB /pair/opt`, `broken`, `not_yet`, `opt_done`, `opt_maxiter`, `scan_done`, `scan_profile`, `scan_running`, `ts/final`. Under `--liveness mtime`:
- `not_yet` and `B97-3c_XTB /pair/freq` are `not run`;
- `broken` is `failed`;
- `scan_running` is `running`;
- every other job is `finished`.

**The stand-in ssh** (prototyped). Written by the tests as an executable `ssh` (mode 755):
```sh
#!/bin/sh
# A stand-in for ssh in orcamon's tests: it drops ssh's options and the host
# and runs the command on this machine. Host `unreachable` fails the way ssh
# does; host `noisy` prints a login banner on stdout first.
while [ $# -gt 0 ]; do
  case "$1" in
    -o|-O) shift 2 ;;
    -*) shift ;;
    *) break ;;
  esac
done
host="$1"; shift
if [ "$host" = "unreachable" ]; then
  echo "ssh: connect to host unreachable port 22: Connection refused" >&2
  exit 255
fi
[ "$host" = "noisy" ] && echo "Welcome to the cluster"
[ $# -eq 0 ] && exit 0
exec /bin/sh -c "$*"
```
With no command after the host (`-O check`, and `connect`'s check) it exits 0 for any host but `unreachable`. It calls `/bin/sh` by its full path, so it still works when a test sets `PATH` to an empty directory (with `ORCAMON_REMOTE_PYTHON` set to an absolute path, nothing after it needs `PATH`).

**The boot line** (prototyped through the stand-in ssh). The remote command is `<python> -c '<BOOT>'` with
`BOOT = 'import sys;n=int(sys.stdin.buffer.readline());exec(compile(sys.stdin.buffer.read(n),"orcamon-helper","exec"))'`.
It is one line with no `!`, `$` or newline, so sh, bash, csh and tcsh all pass it through unchanged.

stdin is `f"{len(source)}\n".encode() + source + json.dumps(request).encode()`; the helper then reads the request from the rest of stdin. Inside `exec` in a `-c` program, `__name__ == "__main__"` holds (checked), so the helper's `if __name__ == "__main__": main()` runs there and not when a test imports the module.

**Prototype measurements** (helper level 6, 64 MiB per call; the plan's level 1 sends about a fifth more):
- A real tree of 21 GB and 41,510 files mirrored as 588 files and 918 MB.
- The first sync took 15 calls: 960 MB read, 257 MB sent, 22 s on this machine.
- A second sync with nothing changed took 1 call: a 77 KB header and no file bytes, 0.05 s.
- `orcamon ls --liveness mtime --json` on the mirror matched the tree on every key of all 80 jobs except `path` and `last_output_age_s`.

`ast.parse(source, feature_version=(3, 6))` rejects `:=` and positional-only parameters, but accepts `f"{x=}"`. So the 3.6 check in RR1 also scans for forbidden text.

## Conventions

- Match the surrounding code: `from __future__ import annotations` at the top of `remote.py` (not of the helper), one-line comments where the reason is not obvious, docstrings that say WHY.
- **The helper is Python 3.6.** In `core/remote_helper.py`, never use:
  - `:=`;
  - positional-only `/` parameters;
  - `from __future__ import annotations`, or annotations at all;
  - `dataclasses`;
  - `capture_output=` or `text=` in `subprocess` (use `stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True`);
  - `datetime.fromisoformat`;
  - `str.removeprefix` / `removesuffix`;
  - an f-string with `=}`.
- New tests go in `tests/test_orcamon.py`, use `check(...)` for every assertion, build trees with `_tree` under `tempfile.TemporaryDirectory()`, restore every environment variable they set in a `finally`, and are added to its `__main__` list as each task says.
- Remote tests use the context manager `_Remote` (RR2), never a real host.
- A new command's README entry is a `### \`orcamon <name>\`` section in `## Command reference` holding `COLUMNS=90 .venv/bin/orcamon <name> --help` in a fenced block, placed where the command sits in `orcamon --help`. When the top `--help` changes, the reference's first block is replaced with `COLUMNS=90 .venv/bin/orcamon --help`.
- No network access.

---

# Phase 1 — the remote side and the mirror

### RR1 — `core/remote_helper.py`: the script that runs on the remote machine

**Why:** the remote side must need nothing installed and must leave nothing running (D2), so it is one standard-library script, sent with each sync, that answers one request and exits; it decides what is mirrored (D3), how it travels (D4) and what is running there (D8).
**Depends on:** none.
**Files:** `src/orcamon/core/remote_helper.py` (new), `tests/test_orcamon.py`.

**Do:**
1. Create `core/remote_helper.py`.
   - Its module docstring says: it runs on the REMOTE machine under Python 3.6 or newer, with the standard library only; how it is started (the `BOOT` line and its stdin, § Facts); and that it is never imported there.
   - Module constants, each with a one-line comment: `PROTOCOL = 1`, `BOOT = '<the line in § Facts>'`, `GENERATED_INP_RE = re.compile(r"(?:_D\d+)?\.scfgrad\.inp$")`, `MAX_SIDE_FILE_BYTES = 64 * 1024 * 1024`, `ZLIB_LEVEL = 1`, `SQUEUE_TIMEOUT_S = 10`.
   - It ends with `if __name__ == "__main__":` / `    main()`.
2. `is_orca_process(name)`: `name == "orca" or name.startswith("orca_")`. `listing(root)`: walk `root` with `os.walk`, sorted, not entering a directory whose name starts with `.`.
   - In each directory, `stems` are the names ending `.inp` that `GENERATED_INP_RE` does not match, without the suffix. A directory with no stems contributes nothing.
   - Otherwise it contributes `<stem>.inp` for every stem, `<stem>.out` for every stem that has one, and every name ending `.xyz` whose size is at most `MAX_SIDE_FILE_BYTES`.
   - Returns `{relative path with "/": [st_ino, st_size, st_mtime_ns]}`. A file whose `os.stat` fails is left out.
3. `squeue_report()`:
   - When `shutil.which("squeue")` is None, it returns `{"present": False, "ok": False, "error": None, "entries": []}`.
   - Otherwise it runs `["squeue", "--noheader", "--user", getpass.getuser(), "--format=%i|%T|%Z|%S"]` (stdout and stderr piped, `universal_newlines=True`, `timeout=SQUEUE_TIMEOUT_S`).
     - On `OSError`, `subprocess.SubprocessError` or a non-zero exit: `{"present": True, "ok": False, "error": <stderr's last line, or "exit N", or str(exc)>, "entries": []}`.
     - On success, each output line split on `|` that has 4 parts with a non-empty first part and a third part starting with `/` gives the entry `[id, STATE upper-cased, os.path.realpath(workdir), start]`. `start` is `time.mktime(time.strptime(text, "%Y-%m-%dT%H:%M:%S"))`, or None when that raises `ValueError`. Every part is stripped first.
     - Returns `{"present": True, "ok": True, "error": None, "entries": [...]}`.
4. `orca_processes()`: `[]` unless `/proc` is a directory. Otherwise, for every numeric `/proc` entry whose `comm` passes `is_orca_process`, it gives `[name, os.path.realpath(readlink cwd), start, args]`:
   - `start` is `btime` from `/proc/stat` plus the 22nd field of `/proc/<pid>/stat` divided by `os.sysconf("SC_CLK_TCK")` (count the fields after the LAST `)`, so it is index 19 of `stat[stat.rfind(")") + 2:].split()`);
   - `args` is `cmdline` split on NUL.
   - `FileNotFoundError`, `PermissionError` and `ProcessLookupError` skip the entry.
5. `plan_chunks(files, known, budget) -> (chunks, pending, complete)`. `chunks` is a list of `(rel, start, end, replace)`.
   - For each `rel` in sorted order, with `ino, size, mtime = files[rel]` and `k = known.get(rel)`:
     - a name ending `.out`: when `k` exists with `k[0] == ino and k[1] <= size`, it is `(rel, k[1], size, False)`, kept only if `size > k[1]`; otherwise `(rel, 0, size, True)`;
     - any other name: `(rel, 0, size, True)` unless `k == [ino, size, mtime]`.
   - `pending` is the sum of `end - start` over everything planned.
   - Then the budget: walk the planned items, stop adding once the bytes added reach `budget`, and cut an `.out` item's `end` to `start + budget - spent` (other items always go whole).
   - `complete` is True when every planned item went in uncut.
6. `main()`:
   - `request = json.loads(sys.stdin.buffer.read().decode("utf-8"))`; `root = os.path.realpath(os.path.expanduser(request["root"]))`.
   - When `root` is not a directory, write the one line `{"protocol": PROTOCOL, "error": "no such directory: " + root}` and return.
   - Otherwise build `files = listing(root)` and `chunks, pending, complete = plan_chunks(files, request.get("known", {}), request.get("budget", 64 * 1024 * 1024))`. Write one JSON line `{"protocol", "root", "time": time.time(), "files", "pending", "chunks": len(chunks), "complete", "squeue": squeue_report(), "processes": orca_processes()}` to `sys.stdout.buffer`.
   - Then, per chunk, read `end - start` bytes at `start` (`b""` on `OSError`), `z = zlib.compress(data, ZLIB_LEVEL)`, write the JSON line `{"path", "offset": start, "replace", "rawlen": len(data), "zlen": len(z)}` and then `z`. Flush at the end.
7. `tests/test_orcamon.py`: two helpers and one test, the test registered in the `__main__` list right after `test_liveness_names_the_job_not_only_the_directory`:
   - `_FAKE_SSH` (the § Facts script) and `_fake_ssh(directory) -> Path` (writes it as `directory / "ssh"`, mode 755). RR1's test does not use them; RR2 does.
   - `_run_helper(request, path_env=None) -> (header, [(chunk header, bytes)])`. It runs `[sys.executable, "-c", remote_helper.BOOT]` with stdin as in § Facts (the source from `Path(remote_helper.__file__).read_bytes()`). The environment is a copy of `os.environ`, with `PATH` replaced when `path_env` is given. It parses the reply.
   - `test_the_remote_helper_answers_in_its_protocol()`, with exactly 7 checks. Its tree is `_tree(tmp / "tree")`, plus `ts/final/start.xyz` = `"1\n\nO 0 0 0\n"` and a sparse `opt_done/big.xyz` of `MAX_SIDE_FILE_BYTES + 1` bytes (`f.truncate(...)`). `fakebin` is a directory holding an executable `squeue` that prints the lines `123|RUNNING|<tree>/scan_running|2026-10-02T10:00:00`, `124|PENDING|<tree>/not_yet|N/A` and `125|RUNNING|/nonexistent/elsewhere|N/A`.
     1. `ast.parse(source, feature_version=(3, 6))` succeeds, and the source contains none of `":="`, `"capture_output"`, `"text=True"`, `"from __future__"`, `"dataclasses"`, `"fromisoformat"`, `"removeprefix"`, `"removesuffix"`, `"=}"`, `"import orcamon"`, `"from orcamon"`, `"from ."`.
     2. `remote_helper.GENERATED_INP_RE.pattern == discovery._GENERATED_INP_RE.pattern`, and `remote_helper.is_orca_process(n) == liveness.is_orca_process(n)` for each of `"orca"`, `"orca_scf_mpi"`, `"orcamon"`, `"orca2"`, `"xorca"`, `""`.
     3. With request `{"protocol": 1, "root": str(tree), "known": {}, "budget": 1 << 30}`: `header["protocol"] == 1`, `header["root"] == os.path.realpath(tree)`, and `set(header["files"])` is the 18 paths of § Facts plus `ts/final/start.xyz`. That is 19 paths, with neither `.scfgrad.inp` file nor `opt_done/big.xyz`.
     4. Same reply: `header["chunks"] == 19 == len(chunks)`, `header["complete"] is True`, every chunk's `zlib.decompress` equals its file's bytes with `offset == 0` and `replace is True`, and `header["pending"]` equals the 19 files' total size.
     5. A second request with `known = header["files"]`: `chunks == 0`, `complete is True`, `pending == 0`.
     6. With `path_env = f"{fakebin}{os.pathsep}{os.environ['PATH']}"`, `header["squeue"]` equals `{"present": True, "ok": True, "error": None, "entries": [["123", "RUNNING", os.path.realpath(tree / "scan_running"), time.mktime(time.strptime("2026-10-02T10:00:00", "%Y-%m-%dT%H:%M:%S"))], ["124", "PENDING", os.path.realpath(tree / "not_yet"), None], ["125", "RUNNING", "/nonexistent/elsewhere", None]]}`. With `path_env` set to an empty temporary directory, it equals `{"present": False, "ok": False, "error": None, "entries": []}`.
     7. A fake ORCA started with `runner.start_orca(_fake_orca(tmp / "bin"), draft, "job", 0.5)` (draft: a directory holding only `job.inp` = `"! B97-3c Opt\n* xyz 0 1\nO 0 0 0\n*\n"`): `header["processes"]` holds an entry whose name is `"orca"`, whose cwd is `os.path.realpath(draft)`, whose start is within 30 s of `time.time()`, and whose args include `"job.inp"`. Stop the fake in a `finally`.
8. Run both verification commands, and afterwards `ps -eo pid,comm,args | grep -E "fake|sleep 60" | grep -v grep`.

**If unsure:** if `os.path.realpath(tree)` differs from `str(tree)` on this machine (a symlinked `/tmp`), build every expected path with `os.path.realpath`, as the checks above already do; do not change the helper to stop resolving.

**Acceptance:**
- `test_the_remote_helper_answers_in_its_protocol` passes its 7 checks, and the `ps` line shows no fake ORCA or `sleep 60` left behind.
- `tests/test_orcamon.py`: 309 `pass`; `tests/test_monitor.py`: 266 `pass`; both `0 failure(s)`.
- `grep -nE "^\s*(import|from)\s" src/orcamon/core/remote_helper.py` lists only standard-library modules.

### RR2 — `core/remote.py`: remote roots, ssh, and the mirror's sync

**Why:** one module owns everything about reaching the remote and keeping the mirror right (D4–D7), so the CLI and the TUI each make one call.
**Depends on:** RR1.
**Files:** `src/orcamon/core/remote.py` (new), `tests/test_orcamon.py`.

**Do:**
1. Create `core/remote.py` (standard library and `orcamon.core` only) with a module docstring giving D1, D3–D7 in prose.
   - Constants, each commented: `MARKER = ".orcamon-remote.json"`, `LOCK = ".orcamon-remote.lock"`, `SYNC_CALL_BYTES = 64 * 1024 * 1024`, `FRESH_S = 10.0`, `CONTROL_PERSIST = "30m"`, `SSH_CONNECT_TIMEOUT_S = 15`, `SYNC_TIMEOUT_S = 600.0`, `MTIME_TOLERANCE_NS = 1_000_000_000`, `MARKER_SCHEMA = 1`.
   - `class RemoteError(Exception)`, whose message says what to do.
   - `@dataclass(frozen=True) class RemoteSpec: host: str; path: str` with `__str__` returning `f"{host}:{path}"`.
2. Free functions:
   - `parse_spec(text) -> RemoteSpec | None`: None when `text` does not match `^([^/:\s]+):(.*)$`, or when `Path(text).expanduser().exists()`; else `RemoteSpec(m[1], m[2])`.
   - `control_dir()`: `steer.state_dir() / "ssh"`, created with `mkdir(parents=True, exist_ok=True, mode=0o700)`.
   - `ssh_command(host, remote_command=None, batch=True, extra=()) -> list[str]`: `shlex.split(os.environ.get("ORCAMON_SSH") or "ssh")`, then the D5 options (with `f"ControlPath={control_dir()}/%C"`), then `-o BatchMode=yes -o ConnectTimeout=15` when `batch`, then `*extra`, `host`, and `remote_command` when given.
   - `connected(host) -> bool`: `ssh_command(host, extra=("-O", "check"))` run with output captured and a 15 s timeout; True on exit 0; False on any failure.
   - `connect(host, interactive) -> int`: 0 when `connected(host)`; otherwise the exit status of `ssh_command(host, "true", batch=not interactive)` run with the caller's stdin, stdout and stderr.
   - `clock_skew(sent, received, remote_time) -> float`: `(sent + received) / 2 - remote_time`.
   - `mirror_root(spec) -> Path` (D6).
3. `@dataclass class SyncResult: calls: int; raw_bytes: int; wire_bytes: int; complete: bool; changed: bool; skipped: bool`.
   `class Mirror`:
   - `__init__(self, spec)` sets `self.spec`, `self.root = mirror_root(spec)`.
   - `state()`: the marker's JSON, or None when it is missing or unreadable.
   - `remote_root`: a property, `state()["remote_root"]` or None.
   - `local_path(self, remote: str) -> Path | None`: `self.root` for the remote root itself, `self.root / rel` for a path under it, None otherwise.
   - `@classmethod containing(cls, path) -> Mirror | None`: walk `Path(path).expanduser().resolve()` and its parents, staying inside `cache.cache_dir() / "remote"`. The first one holding `MARKER` gives `Mirror(RemoteSpec(marker["host"], marker["path"]))`, returned only when its `root` is that directory.
4. `Mirror._call(self, known, budget, batch)`, one helper run:
   - The command is `ssh_command(self.spec.host, f"{shlex.quote(os.environ.get('ORCAMON_REMOTE_PYTHON') or 'python3')} -c {shlex.quote(remote_helper.BOOT)}", batch)`. The request is `{"protocol": 1, "root": self.spec.path, "known": known, "budget": budget}` (stdin as § Facts).
   - Run it with `subprocess.Popen` (stdin, stdout and stderr piped); write and close stdin; `sent` is the time before `Popen` and `received` the time just after the first stdout line is read.
   - When that first line is empty, wait and raise by exit status:
     - 255: `f"cannot reach {host} over ssh: {last stderr line}"`, plus, when `batch`, `f" -- if it asks for a password or a second factor, run \`orcamon connect {host}\` in a terminal first"`;
     - 127, or stderr containing `not found`: `f"{host} has no {python}: orcamon needs Python 3.6 or newer there (set ORCAMON_REMOTE_PYTHON to one)"`;
     - otherwise `f"{host}: the remote command exited with status {code}: {last stderr line}"`.
   - A first line that is not a JSON object with `protocol` raises `f"{host} answered something orcamon cannot read: {line[:120]!r} (does a shell startup file print to stdout?)"`. One with `error` raises `f"{host}: {error}"`.
   - Then read each chunk (its JSON line, then exactly `zlen` bytes) and apply it as it arrives:
     - `replace`: write the bytes to `.<name>.orcamon-tmp` beside the target and `os.replace` it in, creating parent directories;
     - otherwise: open the target `"ab"`. When its size is not the chunk's `offset`, close it, unlink it, and mark the call incomplete, so the next call sends it whole.
   - Wait for the process (`SYNC_TIMEOUT_S`). Return `(header, raw, wire, skew)`, with `skew = clock_skew(sent, received, header["time"])`.
5. `Mirror.sync(self, budget=SYNC_CALL_BYTES, batch=True, max_age=0.0, progress=None) -> SyncResult`:
   - Create `self.root`. Hold `fcntl.flock(LOCK_EX)` on `self.root / LOCK` for the whole sync.
   - When `max_age > 0` and the state says `complete` with `time.time() - synced_unix_s < max_age`, return `SyncResult(0, 0, 0, True, False, True)`.
   - Otherwise loop calls:
     - `known` is the previous state's `files` restricted to entries whose local file exists with exactly the recorded size.
     - After each call:
       - unlink mirror files listed before but absent from `header["files"]`, then remove their parent directories while empty, up to `self.root`;
       - set each listed local file's mtime to the remote `mtime_ns + int(skew * 1e9)` when it differs by more than `MTIME_TOLERANCE_NS` (`os.utime(ns=...)`).
     - Write the marker atomically (`steer.write_json`) with: `{"schema": MARKER_SCHEMA, "host", "path", "remote_root": header["root"], "synced_unix_s": time.time(), "skew_s", "squeue", "processes", "complete", "files": {rel: [ino, local size, mtime_ns]}}`.
     - Call `progress(done, total)` when given: `done` is the file bytes received so far in this sync, and `total` is the bytes received before this call plus this call's `header["pending"]`.
     - Repeat until a call is complete.
   - `changed` is True when any bytes arrived or any file was removed.
6. `tests/test_orcamon.py`:
   - A context manager `_Remote`:
     - like `_Tree`: tree at `<tmp>/tree` via `_tree`, `XDG_CACHE_HOME=<tmp>/cache`, `ORCAMON_ROOT` popped, the `"test"` probe registered;
     - `ORCAMON_SSH` set to `_fake_ssh(<tmp>/bin)` and `ORCAMON_REMOTE_PYTHON` to `sys.executable`;
     - every variable restored on exit;
     - attributes `root`, `dirs`, `spec = f"fakehost:{root}"`, `mirror = remote.Mirror(remote.parse_spec(spec))`.
   - `test_a_remote_root_is_mirrored()`, registered right after `test_the_remote_helper_answers_in_its_protocol`, with exactly 10 checks:
     1. `parse_spec("cluster:/scratch/jobs") == RemoteSpec("cluster", "/scratch/jobs")`, `parse_spec("me@cluster:jobs") == RemoteSpec("me@cluster", "jobs")`, `parse_spec("cluster:") == RemoteSpec("cluster", "")`, and `parse_spec` is None for `"/abs/a:b"`, `"dir/a:b"` and `"plain"`.
     2. `mirror.root == cache_dir() / "remote" / "fakehost" / f"tree-{hashlib.sha1(str(root).encode()).hexdigest()[:8]}"`; and after `r = mirror.sync()`, `r.complete`, the mirrored files (excluding names starting `.orcamon-`) are exactly the 18 of § Facts, and each is byte-identical to its source.
     3. A second `mirror.sync()` has `raw_bytes == 0` and `changed is False`.
     4. After appending `"x" * 999 + "\n"` to the source `opt_done/job.out`, `mirror.sync()` has `raw_bytes == 1000`, the mirrored file equals the source, and its inode is the one it had before.
     5. After replacing the source `scan_done/job.out` with `"short\n"` (written to a temporary file and `os.replace`d), `mirror.sync()` leaves the mirrored file reading `"short\n"` with a NEW inode.
     6. After `shutil.rmtree(<source>/not_yet)`, `mirror.sync()` leaves no `not_yet` directory in the mirror.
     7. After `shutil.rmtree(mirror.root)`, `mirror.sync(budget=4096)` has `calls >= 3` and `complete`, the mirror matches the source again, and the mirrored `opt_done/job.out`'s mtime is within 2 s of the source's.
     8. Errors, each a `RemoteError` whose message contains the quoted text:
        - `Mirror(RemoteSpec("unreachable", str(root))).sync()`: `cannot reach unreachable over ssh` and `orcamon connect unreachable`;
        - host `noisy`: `answered something orcamon cannot read`;
        - with `ORCAMON_REMOTE_PYTHON=/nonexistent/python3`: `has no /nonexistent/python3`;
        - spec `fakehost:/nonexistent/orcamon-test`: `no such directory: /nonexistent/orcamon-test`.
     9. `Mirror.containing(mirror.root / "opt_done" / "job.inp")` has the same `root` and `spec` as `mirror`, and `Mirror.containing(root / "opt_done")` is None.
     10. `remote.clock_skew(100.0, 102.0, 50.0) == 51.0`.
7. Run both verification commands.

**If unsure:** if the stand-in ssh cannot be found by `shlex.split` (a temporary path with spaces), make `_Remote` create its `bin` directory under a path without spaces; do not quote inside `ssh_command`.

**Acceptance:**
- `test_a_remote_root_is_mirrored` passes its 10 checks; no file appears under `/home/madsr2d2/.cache/orcamon/remote`.
- `tests/test_orcamon.py`: 319 `pass`; `tests/test_monitor.py`: 266 `pass`; both `0 failure(s)`.

### RR3 — liveness from the remote machine

**Why:** on a remote root the laptop's own process table and `squeue` know nothing; the remote's do, and the last sync brought them back (D8).
**Depends on:** RR2.
**Files:** `src/orcamon/core/liveness.py`, `src/orcamon/core/remote.py`, `tests/test_orcamon.py`.

**Do:**
1. `liveness.py`:
   - Split the bodies of `running_orca_cwds()` and `running_orca_stems()` into `cwds_from(entries) -> dict[Path, float]` and `stems_from(entries) -> dict[Path, frozenset[str]]`, which take a list of `(name, cwd, started, args)`. The two functions become `return cwds_from(_orca_entries())` and `return stems_from(_orca_entries())`, with unchanged behaviour.
   - In `SlurmProbe`, add `def _processes(self) -> tuple[dict, dict]: return running_orca_cwds(), running_orca_stems()`. In `snapshot`, replace `stems = running_orca_stems()` / `for cwd, started in running_orca_cwds().items():` with `cwds, stems = self._processes()` / `for cwd, started in cwds.items():`. Nothing else in `SlurmProbe` changes.
2. `remote.py`, `class RemoteProbe(SlurmProbe)`, with a docstring giving D8. `__init__(self, mirror, mode="auto", quiet_after=None)` calls `super().__init__(quiet_after)`, keeps `mirror`, and sets:
   - `self.use_slurm = mode == "slurm" or (mode == "auto" and bool(((mirror.state() or {}).get("squeue") or {}).get("present")))`;
   - `self.name = "slurm" if self.use_slurm else "process"`.
3. Its methods read `self.mirror.state()` on each call and move every remote time by `state["skew_s"]`:
   - `entries()` (an instance method): the state's `squeue.entries` whose workdir `mirror.local_path` maps, as `(id, state, local Path .resolve()d, start + skew or None)`; other entries are dropped. The paths are resolved because `lookup` resolves the directory it is asked about.
   - `_processes()`: `cwds_from` and `stems_from` over the state's `processes` mapped and resolved the same way, with each start moved by the skew.
   - `_job_dirs_under(workdir)`: `sorted({ref.path for ref in discover(workdir)})` when `workdir.is_dir()`, else `[]`, uncached.
   - `snapshot(job_dirs=None)`: `super().snapshot(job_dirs)` when `use_slurm`; otherwise `{cwd: Liveness(True, "process", since=t, stems=stems.get(cwd)) for cwd, t in cwds.items()}`.
   - `default(job_dir)`: `super().default(job_dir)` when `use_slurm`, else `Liveness(False, "process")`.
4. `Mirror.probe(self, mode="auto", quiet_after=None)`: `RemoteProbe(self, mode, quiet_after)` for `auto`, `process` and `slurm`; `make_probe(mode, quiet_after)` for any other mode (`mtime`, and the tests' `test`).
5. `tests/test_orcamon.py`, `test_a_remote_root_knows_what_runs_there()`, registered right after `test_a_remote_root_is_mirrored`, inside `_Remote`, with exactly 4 checks:
   1. With the RR1 `fakebin` squeue (its three lines naming this tree's `scan_running` and `not_yet` and `/nonexistent/elsewhere`) first on the helper's `PATH`, sync, then `probe = mirror.probe("auto")` and `snap = probe.snapshot()`. `lookup(snap, probe, mirror.root / "scan_running", "job")` has `alive is True`, `source == "slurm"`, `sched_id == "123"`, and `since` within 2 s of `time.mktime(time.strptime("2026-10-02T10:00:00", "%Y-%m-%dT%H:%M:%S"))`.
      - Put `fakebin` on the `PATH` of the process that runs the stand-in ssh, i.e. `os.environ["PATH"]` restored in a `finally`.
   2. Same snapshot: `not_yet` has `alive is False`, `queued is True`, `sched_id == "124"`, and every key of `snap` lies inside `mirror.root.resolve()`.
   3. Start a fake ORCA in the SOURCE `not_yet` (`runner.start_orca(_fake_orca(...), dirs["not_yet"], "job", 0.5)`) WHILE `PATH` is normal. Then set `PATH` to an empty temporary directory, sync, and build `probe = mirror.probe("auto")`:
      - `probe.name == "process"`;
      - `not_yet` has `alive is True`, `source == "process"`, `stems == frozenset({"job"})`;
      - `opt_done` has `alive is False`, `source == "process"`.
      - Stop the fake in a `finally`.
   4. `mirror.probe("mtime")` is a `MtimeProbe`; and with `PATH` empty again and a fresh sync, `mirror.probe("slurm")` has `name == "slurm"` and gives `opt_done` `alive is None` (its output is younger than `--quiet-after`).
6. Run both verification commands, and the `ps` check of RR1.

**Acceptance:**
- `test_a_remote_root_knows_what_runs_there` passes its 4 checks; `test_slurm_names_what_the_login_node_cannot_see`, `test_squeue_lines_parse` and `test_liveness_names_the_job_not_only_the_directory` pass unchanged; no fake process is left.
- `tests/test_orcamon.py`: 323 `pass`; `tests/test_monitor.py`: 266 `pass`; both `0 failure(s)`.

# Phase 2 — the commands and the TUI

### RR4 — `--root HOST:PATH` for every read command, `orcamon connect`, README and skill

**Why:** the agent and the person query a remote tree with the commands they already know (D6, D7, D9, D10), and need one command to open the connection where the host asks for a second factor (D5).
**Depends on:** RR3.
**Files:** `src/orcamon/cli/__init__.py`, `src/orcamon/cli/commands.py`, `src/orcamon/SKILL.md`, `README.md`, `tests/test_orcamon.py`.

**Do:**
1. `cli/__init__.py`:
   - The module docstring gains, after its `orcamon tui [ROOT]` line, the two lines `    orcamon HOST:PATH              the TUI on a directory of another machine,` / `                                   mirrored over ssh (--root takes it too)`.
   - The `tui_root` help becomes `"directory to watch, or HOST:PATH on another machine (default: --root)"`.
   - After `stop`: `add("connect", "open the ssh connection a remote root uses, typing a password or second factor if asked", "orcamon connect cluster", commands.cmd_connect)` with positional `host` (`metavar="HOST"`) and `--check` (`store_true`, help `"only say whether the connection is open"`).
   - In `main`, inside the `try:` that wraps `args.func(args)` and before it: `code = commands.attach_remote(args)`, returning `code` when it is not None.
2. `commands.py`, `REMOTE_REFUSED = frozenset({"edit", "check", "run", "stop"})` and `attach_remote(args) -> int | None`. It returns None at once for no command and for `view`, `skill` and `connect`.
   - Its mirror is `Mirror(spec)` when `parse_spec(getattr(args, "tui_root", None) or args.root)` gives a spec. Otherwise it is `Mirror.containing(first JOB argument)` when the command has one (`args.job` is a string or a list).
   - It returns None when there is no mirror.
   - A command in `REMOTE_REFUSED` returns `_error(f"\`orcamon {command}\` works only on a local root for now: {mirror.spec} is a mirror of another machine")`.
   - Otherwise it sets `args.mirror = mirror` and `args.root = str(mirror.root)`, and `args.tui_root` too when set. For `tui` it returns None here (RR5 connects).
   - Else it calls `mirror.sync(max_age=remote.FRESH_S, progress=…)`. The progress callback prints `f"orcamon: mirroring {mirror.spec}: {done / 1e6:.0f} of {total / 1e6:.0f} MB"` to stderr only when `total >= 16_000_000`. A `RemoteError` returns `_error(str(exc))`.
   - Then every JOB argument equal to `mirror.remote_root`, or starting with it plus `/`, is replaced by `str(mirror.local_path(arg))`. Returns None.
3. `commands.py`, the rest:
   - `_probe(args)` returns `args.mirror.probe(args.liveness, args.quiet_after)` when `getattr(args, "mirror", None)` is set.
   - In `cmd_wait`'s `poll()`, before the snapshot, when a mirror is set: `mirror.sync()`. On `RemoteError`, print `f"orcamon: sync failed ({exc}); retrying"` to stderr once per wait and go on with the mirror as it is.
   - `cmd_view`'s first line says `watching {mirror.spec} (mirrored at {doc['root']})` instead of `watching {doc['root']}` when `Mirror.containing(Path(doc['root']))` finds one.
   - `cmd_connect(args)`:
     - With `--check`: `connected(host)` prints `f"connected to {host}"` and returns 0; otherwise it returns `_error(f"no open connection to {host}: run \`orcamon connect {host}\` in a terminal")`.
     - Without `--check`: `connect(host, interactive=sys.stdin.isatty())`. On 0 it prints `f"connected to {host}: orcamon reuses this connection for {remote.CONTROL_PERSIST} after its last use"` and returns 0. Otherwise it returns `_error(f"could not connect to {host} (ssh exit {code})")`.
4. `SKILL.md`, "Other rules": replace the bullet `- Another machine: \`ssh HOST orcamon ls --json\` works the same way.` with a bullet in prose. It says:
   - on a root of the form `HOST:PATH` (or `ORCAMON_ROOT` set to one), every read command runs on a local mirror that orcamon brings up to date over ssh first;
   - the paths `orcamon view` prints for such a TUI are mirror paths, which every command accepts;
   - `orcamon edit`, `orcamon check`, `orcamon run` and `orcamon stop` refuse there for now;
   - when a command says it cannot reach the host, ask the person to run `orcamon connect HOST` in a terminal.

   README:
   - a section `## Jobs on another machine` after `## The TUI over ssh`. It OPENS with "Which setup" (D15): the three setups as a short list, saying that the first (orcamon and the agent on the job machine, the person attached over ssh) is the default and the only one where the agent works on while the laptop is closed. Then it covers D1–D10 for a person: what is mirrored and where, the first sync's size, freshness, liveness, the refused commands, `orcamon connect`, `ORCAMON_SSH` and `ORCAMON_REMOTE_PYTHON`, Python 3.6 on the remote, and nothing installed or left running there;
   - the reference's first block and `### \`orcamon tui\`` refreshed;
   - a `### \`orcamon connect\`` section after `### \`orcamon stop\``.
5. `tests/test_orcamon.py`, `test_commands_answer_on_a_remote_root()`, registered right after `test_a_remote_root_knows_what_runs_there`, inside `_Remote`, with exactly 8 checks; `R = ["--root", spec, "--liveness", "mtime"]`, `L = ["--root", str(root), "--liveness", "mtime"]`:
   1. `_json([*R, "ls"])` and `_json([*L, "ls"])` both exit 0. Their `jobs` are the 10 labels of § Facts in the same order and equal on every key except `path` and `last_output_age_s` (those within 5 s of each other). The remote document's `root == str(mirror.root.resolve())`.
   2. `_json([*R, "show", str(root / "opt_done")])` (the REMOTE path): `job.label == "opt_done"`, `job.path == str((mirror.root / "opt_done").resolve())`, `job.status == "finished"`.
   3. `_json(["--liveness", "mtime", "show", str(mirror.root / "opt_done" / "job.inp")])` (a mirror path, no `--root`): `job.label == "opt_done"`, `job.status == "finished"`.
   4. `_json([*R, "wait", "opt_done", "--until", "done", "--timeout", "5"])` exits 0 with `met == ["opt_done"]`. Then a thread sleeps 0.5 s and appends `SYNTHETIC_OUTPUT[len(SYNTHETIC_OUTPUT.split("VIBRATIONAL FREQUENCIES")[0]):]` to the SOURCE `scan_running/job.out`. `_json([*R, "wait", "scan_running", "--until", "done", "--interval", "0.2", "--timeout", "10"])` exits 0 with `met == ["scan_running"]` and its job's `status == "finished"`.
   5. Each of `[*R, "edit", "opt_done", "--rotate-bond", "0", "1", "10", "-o", str(tmp / "x.xyz")]`, `[*R, "check", "opt_done"]`, `[*R, "run", "opt_done", "--dry-run"]` and `[*R, "stop", "opt_done"]` exits 2 with stderr containing `works only on a local root`, and `tmp / "x.xyz"` does not exist.
   6. `_orcamon(["--root", f"unreachable:{root}", "ls"])` exits 2 with stderr containing `cannot reach unreachable over ssh` and `orcamon connect unreachable`.
   7. `_orcamon(["connect", "fakehost"])` exits 0 with stdout starting `connected to fakehost`; `_orcamon(["connect", "unreachable", "--check"])` exits 2 with stderr containing `no open connection to unreachable`.
   8. With a view document written by `steer.write_json(steer.view_path(), {"schema": 1, "pid": os.getpid(), "host": steer.host_name(), "root": str(mirror.root.resolve()), "job": None, "updated_unix_s": time.time()})` (removed in a `finally`), `_orcamon(["view"])`'s first line contains `f"watching {spec} (mirrored at {mirror.root.resolve()})"`.
6. Run both verification commands. Then one manual comparison on a real tree (reads `/home/madsr2d2/masterThesis/computational`, writes only under `/tmp/orcamon_remote`; about 1 min):
   - with `ORCAMON_SSH=/tmp/orcamon_remote/bin/ssh` (the § Facts script, written there, mode 755), `ORCAMON_REMOTE_PYTHON=/home/madsr2d2/dev/orcamon/.venv/bin/python` and the two XDG variables of § Never, run `.venv/bin/orcamon --root fakehost:/home/madsr2d2/masterThesis/computational --liveness mtime ls --json > /tmp/orcamon_remote/remote.json` and `.venv/bin/orcamon --root /home/madsr2d2/masterThesis/computational --liveness mtime ls --json > /tmp/orcamon_remote/local.json`, and compare them as check 1 does;
   - then `rm -rf /tmp/orcamon_remote`.

**Acceptance:**
- `test_commands_answer_on_a_remote_root` passes its 8 checks; `test_the_skill_names_every_command`, `test_the_skill_examples_run` and `test_the_skill_reference_matches_the_parser` pass unchanged.
- The manual comparison: both documents list the same 80 jobs in the same order with no difference on any key but `path` and `last_output_age_s`; the first command printed `orcamon: mirroring …` progress lines to stderr. Report its wall time.
- `git diff b4a1688 -- README.md` shows only the new section, the two refreshed blocks and the new `connect` section.
- `tests/test_orcamon.py`: 331 `pass`; `tests/test_monitor.py`: 266 `pass`; both `0 failure(s)`.

### RR5 — the TUI on a remote root

**Why:** the person's view is the point of moving off the cluster: `orcamon tui HOST:PATH` must open the connection where a prompt can be answered, fill in as the first sync arrives, and keep the mirror fresh without blocking the screen (D5, D7).
**Depends on:** RR4.
**Files:** `src/orcamon/tui/app.py`, `src/orcamon/cli/commands.py`, `README.md`, `tests/test_orcamon.py`.

**Do:**
1. `app.py`:
   - `REMOTE_SYNC_S = 15.0` beside `REFRESH_SECONDS`, commented (D7).
   - `MonitorApp.__init__` gains `mirror=None` (last parameter) and keeps `self.mirror = mirror` and `self._sync_error = None`. When `mirror` is set, `self.probe = mirror.probe(liveness, quiet_after=quiet_after)`.
   - `run(root, args)` passes `mirror=getattr(args, "mirror", None)`.
2. `MonitorApp._sync`, decorated `@work(thread=True, exclusive=True, group="sync")`:
   - `result = self.mirror.sync(progress=lambda done, total: self.call_from_thread(self._mirror_progress))`;
   - then `self.call_from_thread(self._synced, None, result.changed)`; on `RemoteError`, `self.call_from_thread(self._synced, str(exc), False)`.
   - `_mirror_progress()` sets `self._force_discover = True` and calls `self.refresh_all()`.
3. `_synced(self, error, changed)`:
   - On an error: `self.sub_title = f"{self.mirror.spec} · sync failed: {error}"`. When `self._sync_error` was None, also `self.notify(error, title="remote sync failed", severity="error")`.
   - Otherwise: `self.sub_title = f"{self.mirror.spec} · synced {time.strftime('%H:%M:%S')}"`, and when `changed`, `self._force_discover = True` and `self.refresh_all()`.
   - Then `self._sync_error = error`.
4. `on_mount`: when `self.mirror` is set, `self.sub_title = f"{self.mirror.spec} · connecting"`, `self._sync()` and `self.set_interval(REMOTE_SYNC_S, self._sync)`. `action_refresh_now` also calls `self._sync()` when a mirror is set.
5. `commands.py`, `cmd_tui`: after the terminal check, when `args.mirror` is set, `code = remote.connect(args.mirror.spec.host, interactive=True)`. When it is not 0, return `_error(f"could not connect to {host} (ssh exit {code})")`. Then run the TUI on `args.mirror.root`.
   README `## Jobs on another machine`: a paragraph on `orcamon tui HOST:PATH`: it asks for a password or second factor in the terminal before the screen opens; jobs appear as the first sync arrives; it re-syncs every 15 s and on `r`; and the header says when it last synced or why it could not.
6. `tests/test_orcamon.py`, `test_the_tui_watches_a_remote_root()`, registered right after `test_commands_answer_on_a_remote_root`, inside `_Remote` with the mirror NOT synced beforehand. Drive `MonitorApp(mirror.root, liveness="mtime", graphics="text", notify_mode="off", mirror=mirror)` with `run_test(size=(180, 50))` as `test_the_tui_runs_headless` does (create `mirror.root` first). Exactly 3 checks:
   1. Within 15 s, `{job.label for job in app.jobs}` equals the 10 labels of § Facts and every job is `parsed`.
   2. `app.sub_title` starts with `f"fakehost:{root} · synced "`.
   3. Append the rest of `SYNTHETIC_OUTPUT` (as in RR4 check 4) to the SOURCE `scan_running/job.out` and press `r`. Within 10 s the app's `scan_running` job has `status.value == "finished"`.
7. Run both verification commands.

**Acceptance:**
- `test_the_tui_watches_a_remote_root` passes its 3 checks; `test_the_tui_runs_headless` and every other TUI test pass unchanged.
- `tests/test_orcamon.py`: 334 `pass`; `tests/test_monitor.py`: 266 `pass`; both `0 failure(s)`.
- `git diff b4a1688 -- tests/` across the whole plan shows only added tests, fixtures, imports and `__main__` entries; no existing assertion or expected value changed.

---

## Out of scope

1. Remote `edit` and `check` (step 2): writing the edited geometry on the remote, and judging nprocs and memory against the remote machine.
2. Submitting, starting or stopping remote jobs, and SLURM batch scripts (step 3).
3. Sending only what changed in the LISTING: every sync walks the whole remote root; a tree too large for that is narrowed by choosing a smaller root.
4. Mirroring files other than D3's (`.hess`, `.gbw`, `.engrad`, trajectories over 64 MiB), and an `--exclude` that limits what is mirrored.
5. PBS, LSF and other schedulers on the remote; remote machines without `/proc` (their process liveness is empty).
6. Windows on either side; a remote shell that prints to stdout on a non-interactive login (reported, not worked around).
7. Pruning old mirrors from the cache, and a command to list or delete them.
8. Installing the skill anywhere (D11), and any change to the thesis repository.

## Progress template

```markdown
# orcamon — watch jobs on another machine over ssh — Progress

Plan: `docs/plans/PLAN_ORCAMON_REMOTE_READ.md`. Branch `master` from `master` (`<sha of the plan commit>`).

| Task | Status | Commits | Rounds | Note |
|---|---|---|---|---|
| RR1 the remote helper | TODO | | | |
| RR2 the mirror and its sync | TODO | | | |
| RR3 liveness from the remote | TODO | | | |
| RR4 read commands, connect, README, skill | TODO | | | |
| RR5 the TUI on a remote root | TODO | | | |

Statuses: TODO | DONE | BLOCKED

## Suite status

| After | test_monitor pass | test_orcamon pass |
|---|---|---|
| baseline | 266 | 302 |

## Gates

## Deviations (plan said → evidence → what was done)

## Log

## Backlog
```
