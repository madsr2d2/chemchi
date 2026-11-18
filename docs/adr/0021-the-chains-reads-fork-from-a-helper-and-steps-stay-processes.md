# The chain reads through a forking helper, and steps stay real processes
Superseded by ADR 0049: the chain reads in-process, with the working folder and the environment passed as request fields, so the read helper and its fork protocol are gone. Steps that start, wait on or stop a job stay processes.

`core.chain.Reader` used to read a run's tree by starting `chemchi` for every
read: `show`, `input`, `connectivity --list`, `geom`, `freqs`, `freqs --mode`,
`energies`, `measure`, `changes`, `sites --no-fukui` and `barrier`. (Amended 2026-11-18: `chemchi sites` is replaced by `chemchi describe`; its chain read is `read_reactivity`. ADR 0063.) A full
`--ts` exploration made about 1,600 of those processes, and each cost about
122 ms under load, almost all of it importing the CLI again.

The read now goes to one helper per `Reader`: `core.readhelper`, a package
module started as a child (`python -m chemchi.core.readhelper`). It imports
`chemchi.cli` once, then forks a fresh child for each request. The request
carries the command's argv, its working folder and its environment; the child
applies all three and calls the CLI's own `main`, and the reply is the exit
status and the captured stdout and stderr, exactly what `subprocess.run` with
`capture_output=True, text=True` reports. A read through the helper therefore
gives what the command gives, which the identity test pins for every read in
two environments and two working folders. A fork costs about 25 ms, so the
largest `--ts` test fell from 1,645 processes and 162.7 s serial to 248 and
72.7 s.

Measuring before choosing:

- **A real process** was 122 ms, most of it the CLI's import.
- **A fork from an imported parent** was 25 ms.
- **Calling the handler in-process** was 13 ms.
- **Lazy command imports** alone took the import from 102 ms to 74 ms, so they
  were not the approach.

Forking per request, rather than calling the handler in this process, is
deliberate. The chain's workers are threads, so one working-folder change in
the parent is not safe for the others, and a child per read also means no
state carries from one read to the next. The helper is single-threaded so
that forking is safe, and `Reader.command` serialises requests to it: two
threads asking at once each get their own answer, one after the other.

A helper that cannot start (a revision before this module), dies, or does not
answer within `Reader`'s timeout is dropped, its whole process group killed (so
its forked child goes too), and that read and every later one run as a real
process. From the parent a stopped helper and a really slow read look the same,
so both take this path: a stopped helper costs one timeout, and a slow read
times out again as a process, so `subprocess.TimeoutExpired` reaches the caller
after up to twice the timeout. A read the helper cannot reproduce goes to a
real process and keeps the helper: a working folder that has gone, or `main`
raising, whose traceback is the process's. So does a request that changes what
a process takes from its environment at start (`LC_ALL`, `LC_CTYPE`, `LANG`,
`PYTHON*`). The helper runs with `python -P`, so nothing in the explored folder
can be imported, as a real read's `sys.path` never holds it. The helper exits when its
parent closes the request pipe, however the parent ends; while it waits on a
child it watches that pipe, so a `kill -9` of the parent leaves neither the
helper nor the child.

Steps that change or wait on a job (`run`, `wait`, `stop`, `derive`) are not
reads and keep real processes, and so does stopping a running exploration.
`Reader` refuses a command name in neither list, so a new read cannot join
the chain without being declared and covered by the identity test.

Import-time values were the stated risk of importing once. The audit found:

- `core.cache.CACHE_KEY` is a hash of the parser modules' source. The helper
  imports `chemchi` from the arm's own source (the shebang interpreter and
  the environment that names it), so the key is the arm's code's, and the
  cache folder is read from the request's environment at each call.
- `core.chain.Children()` is the run's table of live step processes. Reads
  never consult it, and it is the parent's; a forked child's copy does not
  carry back.
- No core or CLI module reads `os.environ` or the working folder in an
  assignment at import. The one environment-dependent default, the parser's
  `--root` from `CHEMCHI_ROOT`, is read when `main` builds the parser, which
  every request does after applying its own environment.

This reverses the package's assumption that the chain starts every step as a
process. That was never written down, so this ADR is the record. `#314` stays
open: this lowers the cost of each read, but `--status` still makes them.

Rejected:

- **Calling the handler in-process.** The chain's threads share a `Reader`,
  so a working-folder change is not safe, and state would carry between reads.
- **Lazy command imports as the fix.** Imports fell from 102 ms to 74 ms,
  well short of a fork from an imported parent.
- **A new CLI command for the helper.** It is internal machinery: it would
  enter `--help`, the shipped skill's command list and `README.md`, and an
  agent could run it.
- **A long-lived multi-threaded server.** Forking from a multi-threaded
  process is not safe.
- **Starting the helper from the parent's import.** A benchmark arm is
  another revision's code; the helper runs the arm's own, read from its
  interpreter and environment, and a revision without the module falls back
  to real processes.
