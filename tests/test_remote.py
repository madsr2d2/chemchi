"""Remote roots: the helper protocol, the mirror, what runs there, and
the commands that refuse a remote root."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import (
    FAILURES,
    check,
    child_environment,
    run_script,
    suite_tmpdir,
)
from support.fixtures import (
    DONE,
    SYNTHETIC_OUTPUT,
    _Remote,
    _age_tree,
    _cursor_row_key,
    _fake_orca,
    _stamp,
    _tree,
    _until,
    new_smiles_job,
    run_json,
    run_chemchi,
    describe_cli,
)
import os
import subprocess
import sys
import tempfile

def _run_helper(request, path_env=None):
    """Run `core/remote_helper.py` the way `core/remote.py` will: its source
    and the request through the BOOT line's stdin. Returns `(header, chunks)`,
    each chunk a `(its header, the compressed bytes)` pair."""
    import json
    from pathlib import Path

    from chemchi.core import remote_helper

    source = Path(remote_helper.__file__).read_bytes()
    stdin = f"{len(source)}\n".encode() + source + json.dumps(request).encode()
    env = child_environment()
    if path_env is not None:
        env["PATH"] = path_env
    done = subprocess.run([sys.executable, "-c", remote_helper.BOOT],
                          input=stdin, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, env=env)
    line, _, rest = done.stdout.partition(b"\n")
    header = json.loads(line.decode("utf-8"))
    chunks = []
    while rest:
        line, _, body = rest.partition(b"\n")
        meta = json.loads(line.decode("utf-8"))
        chunks.append((meta, body[:meta["zlen"]]))
        rest = body[meta["zlen"]:]
    return header, chunks


def test_the_tui_refuses_to_delete_on_a_remote_root():
    print("\nd on a remote root notifies why and removes nothing, from the "
          "tree, the flat list or a folder row (delete)")
    import asyncio
    import time as _time

    from chemchi.tui.app import DeletePrompt, MonitorApp

    async def drive(t):
        seen = []
        t.mirror.root.mkdir(parents=True, exist_ok=True)
        app = MonitorApp(t.mirror.root, liveness="mtime",
                         notify_mode="off", mirror=t.mirror)
        real = app.notify
        app.notify = lambda message, **kw: (seen.append(str(message)), real(message, **kw))[1]
        async with app.run_test(size=(180, 50)) as pilot:
            table = app.query_one("#job_table")

            async def until(cond, seconds=15.0):
                deadline = _time.monotonic() + seconds
                while not cond() and _time.monotonic() < deadline:
                    await pilot.pause(0.05)
                return cond()

            await until(lambda: app.jobs and all(j.status_known for j in app.jobs))
            await pilot.pause(0.2)
            table.focus()
            await pilot.pause(0.1)
            kept = t.mirror.root / "opt_done" / "job.out"
            stamp = (kept.stat().st_ino, kept.stat().st_mtime)

            app._select_label("opt_done")
            await pilot.pause(0.1)
            await pilot.press("d")
            await pilot.pause(0.2)
            check("d on a remote root's tree notifies and opens no popup",
                  not isinstance(app.screen, DeletePrompt)
                  and any("mirrors" in message for message in seen),
                  f"{type(app.screen).__name__} {seen!r}")

            folder_key = next(row.key.value for row in table.ordered_rows
                              if row.key.value.startswith("dir:"))
            table.move_cursor(row=table.get_row_index(folder_key))
            await pilot.pause(0.1)
            await pilot.press("d")
            await pilot.pause(0.2)
            check("d on a remote root's folder row notifies and opens no popup",
                  not isinstance(app.screen, DeletePrompt)
                  and any("mirrors" in message for message in seen),
                  f"{folder_key!r} {type(app.screen).__name__} {seen!r}")

            await pilot.press("slash")
            await pilot.press(*"opt_done")
            await until(lambda: [row.key.value for row in table.ordered_rows]
                        == ["opt_done"])
            await pilot.press("tab")
            await until(lambda: app.focused is table)
            await pilot.press("d")
            await pilot.pause(0.2)
            check("d on a remote root's flat list notifies and opens no popup",
                  not isinstance(app.screen, DeletePrompt), f"{type(app.screen).__name__}")
            check("no path is removed on the remote mirror",
                  kept.is_file()
                  and (kept.stat().st_ino, kept.stat().st_mtime) == stamp,
                  f"{kept.is_file()} {kept.stat() if kept.exists() else None}")

    with _Remote() as t:
        asyncio.run(drive(t))


# An annotation is evaluated when its function is defined on 3.6: a builtin
# generic subscript, a `|` union and a typing name newer than 3.6 are a
# TypeError there, so none may appear in any annotation of the helper.
_REJECTED_GENERICS = {"list", "dict", "tuple", "set", "frozenset", "type"}
_REJECTED_NAMES = {"Literal", "Final", "Protocol", "TypedDict", "Annotated",
                   "TypeAlias", "ParamSpec", "Self"}


def _annotations_newer_than_36(source: str) -> list[str]:
    """The annotation forms in `source` that Python 3.6 cannot evaluate."""
    import ast

    annotations = []
    for node in ast.walk(ast.parse(source, feature_version=(3, 6))):
        if isinstance(node, ast.arg) and node.annotation is not None:
            annotations.append(node.annotation)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                and node.returns is not None:
            annotations.append(node.returns)
        elif isinstance(node, ast.AnnAssign):
            annotations.append(node.annotation)
    offenders = []
    for annotation in annotations:
        for item in ast.walk(annotation):
            if (isinstance(item, ast.Subscript) and isinstance(item.value, ast.Name)
                    and item.value.id in _REJECTED_GENERICS):
                offenders.append(f"{item.value.id}[...]")
            if isinstance(item, ast.BinOp) and isinstance(item.op, ast.BitOr):
                offenders.append("a `|` union")
            name = (item.attr if isinstance(item, ast.Attribute)
                    else item.id if isinstance(item, ast.Name) else None)
            if name in _REJECTED_NAMES:
                offenders.append(name)
    return sorted(set(offenders))


def _literal_dynamic_import(node) -> str | None:
    """The literal module name of an `__import__(...)` or
    `importlib.import_module(...)` call node, else None."""
    import ast

    if not (isinstance(node, ast.Call) and node.args):
        return None
    function = node.func
    dynamic = ((isinstance(function, ast.Name) and function.id == "__import__")
               or (isinstance(function, ast.Attribute) and function.attr == "import_module"))
    first = node.args[0]
    if dynamic and isinstance(first, ast.Constant) and isinstance(first.value, str):
        return first.value
    return None


def _imports_outside_the_standard_library(source: str) -> list[str]:
    """Every module `source` imports that the helper's standalone run cannot
    resolve: an `import` or `from` at any depth, a relative import, and an
    `__import__` or `importlib.import_module` call with a literal name."""
    import ast
    import sys

    stdlib = set(sys.stdlib_module_names)
    named = []
    offenders = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            named += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                offenders.append("." * node.level + (node.module or ""))
            elif node.module:
                named.append(node.module)
        elif (literal := _literal_dynamic_import(node)) is not None:
            named.append(literal)
    offenders += [name for name in named if name.split(".")[0] not in stdlib]
    return sorted(set(offenders))


def test_remote_helper_imports_only_the_standard_library():
    print("\nthe remote helper: every import, at any depth, is the standard library")
    from pathlib import Path

    from chemchi.core import remote_helper

    source = Path(remote_helper.__file__).read_text()
    check("the helper's own imports are all standard library",
          _imports_outside_the_standard_library(source) == [],
          f"{_imports_outside_the_standard_library(source)}")

    plants = {
        "numpy": source + "\n\ndef _planted():\n    import numpy\n",
        "rdkit": source + "\n\ndef _planted():\n    if True:\n        from rdkit import Chem\n",
        "chemchi": source + "\n\ndef _planted():\n    try:\n        import chemchi.core\n"
                            "    except ImportError:\n        pass\n",
        "yaml": source + "\n\nif False:\n    import yaml\n",
        "psutil": source + "\n\nthing = __import__(\"psutil\")\n",
        "tomli": source + "\n\nimport importlib\nthing = importlib.import_module(\"tomli\")\n",
    }
    for name, planted in plants.items():
        found = _imports_outside_the_standard_library(planted)
        check(f"a planted nested import of {name} is named",
              found == [name if name != "chemchi" else "chemchi.core"], f"{found}")
    relative = _imports_outside_the_standard_library(
        source + "\n\ndef _planted():\n    from . import liveness\n")
    check("a relative import fails, since the helper runs standalone",
          relative == ["."], f"{relative}")
    annotated = _imports_outside_the_standard_library(
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import numpy\n")
    check("an import under TYPE_CHECKING counts",
          annotated == ["numpy"], f"{annotated}")


def test_the_remote_helper_answers_in_its_protocol():  # noqa: PLR0915
    print("\nthe remote helper: 3.6 source, listing, chunks, squeue, processes")
    import ast
    import time as _time
    import zlib
    from pathlib import Path

    from chemchi.core import discovery, liveness, remote_helper, runner

    source = Path(remote_helper.__file__).read_text()
    newer = (":=", "capture_output", "text=True", "from __future__", "dataclasses",
             "fromisoformat", "removeprefix", "removesuffix", "=}",
             "import chemchi", "from chemchi", "from .")
    try:
        ast.parse(source, feature_version=(3, 6))
        parses = True
        why = ""
    except SyntaxError as exc:
        parses = False
        why = str(exc)
    found = [text for text in newer if text in source]
    check("the source parses as Python 3.6 and uses nothing newer",
          parses and not found, f"parses={parses} {why} found={found}")

    offenders = _annotations_newer_than_36(source)
    check("no annotation uses a form Python 3.6 cannot evaluate",
          not offenders, f"{offenders}")

    names = ("orca", "orca_scf_mpi", "chemchi", "orca2", "xorca", "")
    check("the helper shares discovery's generated-input rule and liveness's ORCA names",
          remote_helper.GENERATED_INP_RE.pattern == discovery._GENERATED_INP_RE.pattern
          and all(remote_helper.is_orca_process(n) == liveness.is_orca_process(n) for n in names),
          f"pattern={remote_helper.GENERATED_INP_RE.pattern} "
          f"names={[(n, remote_helper.is_orca_process(n), liveness.is_orca_process(n)) for n in names]}")

    with tempfile.TemporaryDirectory(prefix="chemchi_helper_") as tmpdir:
        tmp = Path(tmpdir)
        tree = tmp / "tree"
        dirs = _tree(tree)
        (dirs["ts/final"] / "start.xyz").write_text("1\n\nO 0 0 0\n")
        with open(dirs["opt_done"] / "big.xyz", "wb") as f:
            f.truncate(remote_helper.MAX_SIDE_FILE_BYTES + 1)
        expected = {
            "B97-3c_XTB /pair/freq.inp", "B97-3c_XTB /pair/opt.inp", "B97-3c_XTB /pair/opt.out",
            "broken/job.inp", "broken/job.out", "not_yet/job.inp",
            "opt_done/job.inp", "opt_done/job.out",
            "opt_maxiter/job.inp", "opt_maxiter/job.out",
            "scan_done/job.inp", "scan_done/job.out",
            "scan_profile/job.inp", "scan_profile/job.out",
            "scan_running/job.inp", "scan_running/job.out",
            "ts/final/job.inp", "ts/final/job.out", "ts/final/start.xyz",
        }
        header, chunks = _run_helper(
            {"protocol": 1, "root": str(tree), "known": {}, "budget": 1 << 30})
        check("the listing is every job file in the tree, and no side-file over the limit",
              header["protocol"] == 1 and header["root"] == os.path.realpath(tree)
              and set(header["files"]) == expected and len(expected) == 19,
              f"{sorted(header['files'])}")

        total = sum((tree / rel).stat().st_size for rel in expected)
        whole = all(
            zlib.decompress(blob) == (tree / meta["path"]).read_bytes()
            and meta["offset"] == 0 and meta["replace"] is True
            for meta, blob in chunks)
        check("the whole tree is planned, complete, and sent as compressed whole files",
              header["chunks"] == 19 == len(chunks) and header["complete"] is True
              and whole and header["pending"] == total,
              f"chunks={header['chunks']}/{len(chunks)} complete={header['complete']} "
              f"pending={header['pending']} total={total} whole={whole}")

        again, nothing = _run_helper(
            {"protocol": 1, "root": str(tree), "known": header["files"], "budget": 1 << 30})
        check("a second request knowing the listing sends nothing",
              again["chunks"] == 0 and nothing == []
              and again["complete"] is True and again["pending"] == 0,
              f"{again['chunks']} {len(nothing)} {again['complete']} {again['pending']}")

        fakebin = tmp / "fakebin"
        fakebin.mkdir()
        running, queued = tree / "scan_running", tree / "not_yet"
        squeue = fakebin / "squeue"
        squeue.write_text("#!/bin/sh\n"
                          f"echo '123|RUNNING|{running}|2026-10-02T10:00:00'\n"
                          f"echo '124|PENDING|{queued}|N/A'\n"
                          "echo '125|RUNNING|/nonexistent/elsewhere|N/A'\n")
        squeue.chmod(0o755)
        started = _time.mktime(_time.strptime("2026-10-02T10:00:00", "%Y-%m-%dT%H:%M:%S"))
        with_squeue, _ = _run_helper(
            {"protocol": 1, "root": str(tree), "known": header["files"]},
            path_env=f"{fakebin}{os.pathsep}{os.environ['PATH']}")
        emptybin = tmp / "emptybin"
        emptybin.mkdir()
        without_squeue, _ = _run_helper(
            {"protocol": 1, "root": str(tree), "known": header["files"]},
            path_env=str(emptybin))
        expected_squeue = {
            "present": True, "ok": True, "error": None,
            "entries": [
                ["123", "RUNNING", os.path.realpath(running), started],
                ["124", "PENDING", os.path.realpath(queued), None],
                ["125", "RUNNING", "/nonexistent/elsewhere", None],
            ]}
        check("squeue is read when it is on PATH, and its absence is not an error",
              with_squeue["squeue"] == expected_squeue
              and without_squeue["squeue"] ==
              {"present": False, "ok": False, "error": None, "entries": []},
              f"with={with_squeue['squeue']} without={without_squeue['squeue']}")

        draft = tmp / "draft"
        draft.mkdir()
        (draft / "job.inp").write_text("! B97-3c Opt\n* xyz 0 1\nO 0 0 0\n*\n")
        fake = _fake_orca(tmp / "bin")
        pids = []
        try:
            pid, code, tail = runner.start_orca(fake, draft, "job", 0.5)
            pids.append(pid)
            running_now, _ = _run_helper(
                {"protocol": 1, "root": str(tree), "known": header["files"]})
            entries = [entry for entry in running_now["processes"]
                       if entry[0] == "orca" and entry[1] == os.path.realpath(draft)]
            check("a fake ORCA on this machine is reported with its start and args",
                  code is None and any(abs(entry[2] - _time.time()) < 30
                                       and "job.inp" in entry[3] for entry in entries),
                  f"code={code} tail={tail} processes={running_now['processes']}")
        finally:
            runner.stop_tree(pids, 1.0)


def test_a_remote_root_is_mirrored():  # noqa: PLR0915
    print("\nthe mirror: specs, the first sync, appends, replacements, removals, budget, errors")
    import hashlib
    import shutil

    from chemchi.core import remote
    from chemchi.core.cache import cache_dir

    with _Remote() as t:
        check("HOST:PATH parses, and a local path that happens to hold a colon stays local",
              remote.parse_spec("cluster:/scratch/jobs") == remote.RemoteSpec("cluster", "/scratch/jobs")
              and remote.parse_spec("me@cluster:jobs") == remote.RemoteSpec("me@cluster", "jobs")
              and remote.parse_spec("cluster:") == remote.RemoteSpec("cluster", "")
              and remote.parse_spec("/abs/a:b") is None
              and remote.parse_spec("dir/a:b") is None
              and remote.parse_spec("plain") is None)

        expected_root = (cache_dir() / "remote" / "fakehost"
                         / f"tree-{hashlib.sha1(str(t.root).encode()).hexdigest()[:8]}")
        expected = {
            "B97-3c_XTB /pair/freq.inp", "B97-3c_XTB /pair/opt.inp", "B97-3c_XTB /pair/opt.out",
            "broken/job.inp", "broken/job.out", "not_yet/job.inp",
            "opt_done/job.inp", "opt_done/job.out",
            "opt_maxiter/job.inp", "opt_maxiter/job.out",
            "scan_done/job.inp", "scan_done/job.out",
            "scan_profile/job.inp", "scan_profile/job.out",
            "scan_running/job.inp", "scan_running/job.out",
            "ts/final/job.inp", "ts/final/job.out",
        }
        first = t.mirror.sync()
        mirrored = {str(p.relative_to(t.mirror.root)) for p in t.mirror.root.rglob("*")
                    if p.is_file() and not p.name.startswith(".chemchi-")}
        identical = all((t.mirror.root / rel).read_bytes() == (t.root / rel).read_bytes()
                        for rel in expected)
        check("the first sync fills the mirror root with all 18 files, byte for byte",
              t.mirror.root == expected_root and first.complete
              and mirrored == expected and identical,
              f"root={t.mirror.root} want={expected_root} complete={first.complete} "
              f"missing={sorted(expected - mirrored)} extra={sorted(mirrored - expected)} "
              f"identical={identical}")

        second = t.mirror.sync()
        check("a second sync sends no file bytes and reports no change",
              second.raw_bytes == 0 and second.changed is False, f"{second}")

        inode = (t.mirror.root / "opt_done" / "job.out").stat().st_ino
        with open(t.root / "opt_done" / "job.out", "ab") as f:
            f.write(("x" * 999 + "\n").encode())
        appended = t.mirror.sync()
        check("an appended .out sends only the new bytes and keeps its inode",
              appended.raw_bytes == 1000
              and (t.mirror.root / "opt_done" / "job.out").read_bytes()
              == (t.root / "opt_done" / "job.out").read_bytes()
              and (t.mirror.root / "opt_done" / "job.out").stat().st_ino == inode,
              f"raw={appended.raw_bytes} inode={inode}")

        old_inode = (t.mirror.root / "scan_done" / "job.out").stat().st_ino
        replacement = t.root / "scan_done" / ".replacement"
        replacement.write_text("short\n")
        os.replace(replacement, t.root / "scan_done" / "job.out")
        t.mirror.sync()
        content = (t.mirror.root / "scan_done" / "job.out").read_text()
        new_inode = (t.mirror.root / "scan_done" / "job.out").stat().st_ino
        check("a source .out replaced through os.replace restarts the mirror with a new inode",
              content == "short\n" and new_inode != old_inode,
              f"content={content!r} inode={old_inode}->{new_inode}")

        shutil.rmtree(t.root / "not_yet")
        removed = t.mirror.sync()
        expected.discard("not_yet/job.inp")
        check("a source directory that is gone leaves the mirror",
              not (t.mirror.root / "not_yet").exists() and removed.changed is True,
              f"exists={(t.mirror.root / 'not_yet').exists()} changed={removed.changed}")

        shutil.rmtree(t.mirror.root)
        rebuilt = t.mirror.sync(budget=4096)
        mirrored = {str(p.relative_to(t.mirror.root)) for p in t.mirror.root.rglob("*")
                    if p.is_file() and not p.name.startswith(".chemchi-")}
        identical = all((t.mirror.root / rel).read_bytes() == (t.root / rel).read_bytes()
                        for rel in expected)
        drift = abs((t.mirror.root / "opt_done" / "job.out").stat().st_mtime
                    - (t.root / "opt_done" / "job.out").stat().st_mtime)
        check("a small budget takes several calls, still completes, and keeps the mtimes",
              rebuilt.calls >= 3 and rebuilt.complete
              and mirrored == expected and identical and drift < 2,
              f"calls={rebuilt.calls} complete={rebuilt.complete} "
              f"missing={sorted(expected - mirrored)} extra={sorted(mirrored - expected)} "
              f"identical={identical} drift={drift:.3f}")

        def message(mirror):
            try:
                mirror.sync()
            except remote.RemoteError as exc:
                return str(exc)
            return None

        unreachable = message(remote.Mirror(remote.RemoteSpec("unreachable", str(t.root))))
        noisy = message(remote.Mirror(remote.RemoteSpec("noisy", str(t.root))))
        os.environ["CHEMCHI_REMOTE_PYTHON"] = "/nonexistent/python3"
        try:
            no_python = message(t.mirror)
        finally:
            os.environ["CHEMCHI_REMOTE_PYTHON"] = sys.executable
        missing = message(remote.Mirror(
            remote.RemoteSpec("fakehost", "/nonexistent/chemchi-test")))
        wanted = [
            (unreachable, "cannot reach unreachable over ssh"),
            (unreachable, "chemchi connect unreachable"),
            (noisy, "answered something chemchi cannot read"),
            (no_python, "has no /nonexistent/python3"),
            (missing, "no such directory: /nonexistent/chemchi-test"),
        ]
        check("each failure is a RemoteError that says what to do",
              all(text is not None and needle in text for text, needle in wanted),
              f"unreachable={unreachable!r} noisy={noisy!r} "
              f"no_python={no_python!r} missing={missing!r}")

        found = remote.Mirror.containing(t.mirror.root / "opt_done" / "job.inp")
        check("a mirror path names its mirror; a source path names none",
              found is not None and found.root == t.mirror.root
              and found.spec == t.mirror.spec
              and remote.Mirror.containing(t.root / "opt_done") is None,
              f"found={None if found is None else (str(found.root), str(found.spec))}")

        check("clock skew is the round trip's midpoint minus the remote's clock",
              remote.clock_skew(100.0, 102.0, 50.0) == 51.0)


def test_a_remote_root_knows_what_runs_there():  # noqa: PLR0915
    print("\nthe remote's liveness: its squeue, its process table, the local mtime mode")
    import time as _time

    from chemchi.core import liveness, runner

    with _Remote() as t:
        fakebin = t.root.parent / "fakebin"
        fakebin.mkdir()
        squeue = fakebin / "squeue"
        squeue.write_text("#!/bin/sh\n"
                          f"echo '123|RUNNING|{t.dirs['scan_running']}|2026-10-02T10:00:00'\n"
                          f"echo '124|PENDING|{t.dirs['not_yet']}|N/A'\n"
                          "echo '125|RUNNING|/nonexistent/elsewhere|N/A'\n")
        squeue.chmod(0o755)

        saved = os.environ.get("PATH", "")
        try:
            os.environ["PATH"] = f"{fakebin}{os.pathsep}{saved}"
            t.mirror.sync()
        finally:
            os.environ["PATH"] = saved
        probe = t.mirror.probe("auto")
        snap = probe.snapshot()
        job = liveness.lookup(snap, probe, t.mirror.root / "scan_running", "job")
        started = _time.mktime(_time.strptime("2026-10-02T10:00:00", "%Y-%m-%dT%H:%M:%S"))
        check("the remote's squeue names the mirrored job, moved by the clock skew",
              job.alive is True and job.source == "slurm" and job.sched_id == "123"
              and job.since is not None and abs(job.since - started) < 2,
              f"{probe.name} {job}")

        queued = liveness.lookup(snap, probe, t.mirror.root / "not_yet", "job")
        inside = t.mirror.root.resolve()
        check("a pending remote job is queued, and every key of the snapshot is in the mirror",
              queued.alive is False and queued.queued is True and queued.sched_id == "124"
              and all(key == inside or inside in key.parents for key in snap),
              f"{queued} keys={sorted(map(str, snap))}")

        emptybin = t.root.parent / "emptybin"
        emptybin.mkdir()
        pids = []
        try:
            fake = _fake_orca(t.root.parent / "bin")
            pid, _code, _tail = runner.start_orca(fake, t.dirs["not_yet"], "job", 0.5)
            pids.append(pid)
            os.environ["PATH"] = str(emptybin)
            t.mirror.sync()
            process_probe = t.mirror.probe("auto")
            process_snap = process_probe.snapshot()
            running = liveness.lookup(process_snap, process_probe,
                                      t.mirror.root / "not_yet", "job")
            done = liveness.lookup(process_snap, process_probe,
                                   t.mirror.root / "opt_done", "job")
            check("without squeue the remote's process table names the running job",
                  process_probe.name == "process" and running.alive is True
                  and running.source == "process" and running.stems == frozenset({"job"})
                  and done.alive is False and done.source == "process",
                  f"{process_probe.name} {running} {done}")
        finally:
            os.environ["PATH"] = saved
            runner.stop_tree(pids, 1.0)

        try:
            os.environ["PATH"] = str(emptybin)
            t.mirror.sync()
            slurm_probe = t.mirror.probe("slurm")
            quiet = liveness.lookup(slurm_probe.snapshot(), slurm_probe,
                                    t.mirror.root / "opt_done", "job")
            mtime_probe = t.mirror.probe("mtime")
            check("mtime stays a local probe, and explicit slurm reads the mirrored queue",
                  isinstance(mtime_probe, liveness.MtimeProbe) and slurm_probe.name == "slurm"
                  and quiet.alive is None,
                  f"{type(mtime_probe).__name__} {slurm_probe.name} {quiet}")
        finally:
            os.environ["PATH"] = saved


def test_commands_answer_on_a_remote_root():  # noqa: PLR0915
    print("\na remote root: the read commands, the refusals, connect, and the view path")
    import threading
    import time as _time

    from chemchi.core import steer

    with _Remote() as t:
        root, spec, mirror = t.root, t.spec, t.mirror
        R = ["--root", spec, "--liveness", "mtime"]
        L = ["--root", str(root), "--liveness", "mtime"]

        code_r, doc_r, err_r = run_json([*R, "ls"])
        code_l, doc_l, err_l = run_json([*L, "ls"])
        labels = ["B97-3c_XTB /pair/freq", "B97-3c_XTB /pair/opt", "broken", "not_yet",
                  "opt_done", "opt_maxiter", "scan_done", "scan_profile", "scan_running",
                  "ts/final"]
        jobs_r = (doc_r or {}).get("jobs", [])
        jobs_l = (doc_l or {}).get("jobs", [])
        keys = {k for j in jobs_r for k in j} - {"path", "last_output_age_s"}

        def ages_close(r, l):
            a, b = r["last_output_age_s"], l["last_output_age_s"]
            return (a is None) == (b is None) and (a is None or abs(a - b) <= 5)

        same = (len(jobs_r) == len(jobs_l) == len(labels)
                and [j["label"] for j in jobs_r] == labels
                and all(all(r[k] == l[k] for k in keys) for r, l in zip(jobs_r, jobs_l))
                and all(ages_close(r, l) for r, l in zip(jobs_r, jobs_l)))
        check("ls answers the same on HOST:PATH as locally, paths and ages aside",
              code_r == 1 and code_l == 1 and same
              and (doc_r or {}).get("root") == str(mirror.root.resolve()),
              f"{code_r}/{code_l} equal={same} root={(doc_r or {}).get('root')} "
              f"want={mirror.root.resolve()} err={err_r}{err_l}")

        code, doc, err = run_json([*R, "show", str(root / "opt_done")])
        job = (doc or {}).get("job") or {}
        check("show takes the remote path and answers from the mirror",
              code == 0 and job.get("label") == "opt_done"
              and job.get("path") == str((mirror.root / "opt_done").resolve())
              and job.get("status") == "finished",
              f"{code} {job.get('path')} {job.get('status')} {err}")

        code, doc, err = run_json(["--liveness", "mtime", "show",
                                str(mirror.root / "opt_done" / "job.inp")])
        job = (doc or {}).get("job") or {}
        check("a mirror path is a handle: show reads it with no --root",
              code == 0 and job.get("label") == "opt_done"
              and job.get("status") == "finished",
              f"{code} {job.get('label')} {job.get('status')} {err}")

        def append_later():
            _time.sleep(0.5)
            with open(t.dirs["scan_running"] / "job.out", "ab") as f:
                f.write(SYNTHETIC_OUTPUT[
                    len(SYNTHETIC_OUTPUT.split("VIBRATIONAL FREQUENCIES")[0]):].encode())

        code, doc, err = run_json([*R, "wait", "opt_done", "--until", "done", "--timeout", "5"])
        first_met = (doc or {}).get("met")
        thread = threading.Thread(target=append_later)
        thread.start()
        try:
            code2, doc2, err2 = run_json([*R, "wait", "scan_running", "--until", "done",
                                       "--interval", "0.2", "--timeout", "10"])
        finally:
            thread.join()
        job2 = ((doc2 or {}).get("jobs") or [{}])[0]
        check("wait on the remote root sees the append the remote tree gets",
              code == 0 and first_met == ["opt_done"] and code2 == 0
              and (doc2 or {}).get("met") == ["scan_running"]
              and job2.get("status") == "finished",
              f"{code} {first_met} / {code2} {(doc2 or {}).get('met')} "
              f"{job2.get('status')} err={err}{err2}")

        tmp = t.root.parent
        refused = [
            [*R, "edit", "opt_done", "--rotate-bond", "0", "1", "10", "-o", str(tmp / "x.xyz")],
            [*R, "check", "opt_done"],
            [*R, "run", "opt_done", "--dry-run"],
            [*R, "stop", "opt_done"],
            [*R, "displace", "opt_done", "--mode", "6"],
        ]
        results = []
        for argv in refused:
            code, out, err = run_chemchi(argv)
            results.append((code, err))
        check("edit, check, run, stop and displace refuse a remote root, and write nothing",
              all(code == 2 and "works only on a local root" in err for code, err in results)
              and not (tmp / "x.xyz").exists(),
              f"{results}")

        code, out, err = run_chemchi(["--root", f"unreachable:{root}", "ls"])
        check("a host chemchi cannot reach exits 2 and says how to connect",
              code == 2 and "cannot reach unreachable over ssh" in err
              and "chemchi connect unreachable" in err,
              f"{code} {err}")

        code, out, err = run_chemchi(["connect", "fakehost"])
        code2, out2, err2 = run_chemchi(["connect", "unreachable", "--check"])
        check("connect opens (or reuses) a connection; --check only looks",
              code == 0 and out.startswith("connected to fakehost")
              and code2 == 2 and "no open connection to unreachable" in err2,
              f"{code} {out[:80]!r} / {code2} {err2!r}")

        view = steer.view_path()
        steer.write_json(view, {"schema": 1, "pid": os.getpid(), "host": steer.host_name(),
                                "root": str(mirror.root.resolve()), "job": None,
                                "updated_unix_s": _time.time()})
        try:
            code, out, err = run_chemchi(["view"])
        finally:
            view.unlink(missing_ok=True)
        lines = out.splitlines()
        check("view names the remote root it is a mirror of",
              code == 0 and bool(lines)
              and f"watching {spec} (mirrored at {mirror.root.resolve()})" in lines[0],
              f"{code} {lines[:1]} {err}")


def test_derive_clean_and_files_refuse_a_remote_root():
    print("\na remote root: derive, clean and files refuse like edit does")
    with _Remote() as t:
        R = ["--root", t.spec, "--liveness", "mtime"]
        tmp = t.root.parent
        (t.root / "opt_done" / "job_D00009.gbw").write_text("")

        code, out, err = run_chemchi([*R, "derive", "opt_done", "--no-focus",
                                   "--draft", str(tmp / "drv")])
        check("derive refuses the remote root and writes no draft",
              code == 2 and "works only on a local root" in err
              and not (tmp / "drv").exists(),
              f"{code} {out!r} {err!r}")

        code, out, err = run_chemchi([*R, "clean", "opt_done", "--scratch", "--yes"])
        check("clean refuses the remote root and deletes no scratch",
              code == 2 and "works only on a local root" in err
              and (t.root / "opt_done" / "job_D00009.gbw").exists(),
              f"{code} {out!r} {err!r}")

        code, out, err = run_chemchi([*R, "files", "opt_done"])
        check("files refuses the remote root",
              code == 2 and "works only on a local root" in err,
              f"{code} {out!r} {err!r}")


def test_the_tui_watches_a_remote_root():
    print("\nthe TUI on a remote root: the first sync fills it in, `r` syncs again")
    import asyncio
    import time as _time

    from chemchi.tui.app import MonitorApp

    labels = {"B97-3c_XTB /pair/freq", "B97-3c_XTB /pair/opt", "broken", "not_yet",
              "opt_done", "opt_maxiter", "scan_done", "scan_profile", "scan_running",
              "ts/final"}

    async def drive(t):
        t.mirror.root.mkdir(parents=True, exist_ok=True)
        app = MonitorApp(t.mirror.root, liveness="mtime",
                         notify_mode="off", mirror=t.mirror)
        async with app.run_test(size=(180, 50)) as pilot:
            deadline = _time.monotonic() + 15
            while (not (app.jobs and all(job.status_known for job in app.jobs))
                   and _time.monotonic() < deadline):
                await pilot.pause(0.05)
            check("the first sync fills the table with every job, parsed",
                  {job.label for job in app.jobs} == labels
                  and all(job.status_known for job in app.jobs),
                  f"{sorted(job.label for job in app.jobs)}")

            check("the header says the mirror synced",
                  app.sub_title.startswith(f"fakehost:{t.root} · synced "), app.sub_title)

            with open(t.dirs["scan_running"] / "job.out", "ab") as f:
                f.write(SYNTHETIC_OUTPUT[
                    len(SYNTHETIC_OUTPUT.split("VIBRATIONAL FREQUENCIES")[0]):].encode())
            await pilot.press("r")
            deadline = _time.monotonic() + 10
            job = None
            while _time.monotonic() < deadline:
                job = next((j for j in app.jobs if j.label == "scan_running"), None)
                if job is not None and job.status.value == "finished":
                    break
                await pilot.pause(0.05)
            check("`r` re-syncs, and the append the remote tree got is finished",
                  job is not None and job.status.value == "finished",
                  None if job is None else job.status.value)

    with _Remote() as t:
        asyncio.run(drive(t))


def test_new_and_build_refuse_a_remote_root():
    print("\na remote root: new and build refuse like edit does, before any ssh")
    with _Remote() as t:
        tmp = t.root.parent
        # `unreachable` is the stand-in ssh's unreachable host, so a command
        # that got as far as the mirror would fail with `cannot reach`; the
        # refusal must come first.
        R = ["--root", f"unreachable:{t.root}", "--liveness", "mtime"]
        results = []
        for argv in ([*R, "build", "foo", "--at", "1", "--fragment", "[*:1]C",
                      "-o", str(tmp / "b.xyz")],
                     [*R, "new", str(tmp / "w.xyz"), "--charge", "0", "--mult", "1",
                      "--draft", str(tmp / "n")]):
            results.append(run_chemchi(argv))
        check("new and build refuse the remote root before ssh and write nothing",
              all(code == 2 and "works only on a local root" in err
                  and "cannot reach" not in err for code, out, err in results)
              and not (tmp / "b.xyz").exists() and not (tmp / "n").exists(),
              f"{[(code, err) for code, out, err in results]}")


def test_a_failed_remote_sync_takes_the_status_line_once():
    print("\na remote sync's failure is on the status line and is not said twice")
    import asyncio
    import time as _time

    from chemchi.core import remote
    from chemchi.tui.app import MonitorApp

    async def drive(t):
        t.mirror.root.mkdir(parents=True, exist_ok=True)
        app = MonitorApp(t.mirror.root, liveness="mtime", notify_mode="off",
                         mirror=t.mirror)
        async with app.run_test(size=(180, 50)) as pilot:
            deadline = _time.monotonic() + 15
            while _time.monotonic() < deadline and "· synced " not in app.sub_title:
                await pilot.pause(0.05)
            check("the first sync lands on the status line",
                  "· synced " in app.sub_title, app.sub_title)

            def fail(*_args, **_kwargs):
                raise remote.RemoteError("connection lost")

            t.mirror.sync = fail
            app._sync()
            wanted = f"{t.spec} · sync failed: connection lost"
            shown = lambda: (app.sub_title == wanted
                             and app.query_one("#job_table").border_subtitle == wanted)
            deadline = _time.monotonic() + 8
            while _time.monotonic() < deadline and not shown():
                await pilot.pause(0.05)
            check("the status line carries the failure", shown(), app.sub_title)
            check("and no notification repeats it",
                  not app._notifications, f"{app._notifications}")

    with _Remote() as t:
        asyncio.run(drive(t))


def test_the_opening_follows_the_first_pass_on_a_remote_root():
    print("\nthe start: a remote root's empty-mirror pass does not retire the "
          "rule; the pass after its first sync lands (#212, #217)")
    import asyncio

    from chemchi.tui.app import MonitorApp

    async def drive(t):
        t.mirror.root.mkdir(parents=True, exist_ok=True)
        app = MonitorApp(t.mirror.root, liveness="mtime",
                         notify_mode="off", mirror=t.mirror)
        async with app.run_test(size=(180, 50)) as pilot:
            seen = await _until(
                lambda: app.selected_label == "scan_running"
                and app.jobs and all(job.status_known for job in app.jobs), 15, pilot)
            await pilot.pause(0.3)
            check("the selection and cursor are on the running Job the newest "
                  "log names",
                  seen and _cursor_row_key(app) == "scan_running",
                  f"{app.selected_label!r} {_cursor_row_key(app)!r}")
            job = next((one for one in app.jobs if one.label == "scan_running"), None)
            check("and that Job's status is running",
                  job is not None and job.status.value == "running",
                  None if job is None else job.status.value)

    with _Remote() as t:
        _age_tree(t.root, 3600)
        _stamp(t.dirs["scan_running"] / "job.out", 5)
        _stamp(t.dirs["not_yet"] / "job.inp", 1)
        asyncio.run(drive(t))


def test_a_remote_first_sync_in_several_calls_keeps_the_opening():
    print("\na remote root whose first sync takes several calls (a tree over "
          "SYNC_CALL_BYTES): the opening still ends on the running Job (#212)")
    import asyncio
    import functools

    from chemchi.tui.app import MonitorApp

    async def drive(t):
        t.mirror.root.mkdir(parents=True, exist_ok=True)
        # The real budget is 64 MB per call; a small one makes this small tree
        # sync the way a large tree does, a few files per call, in path order.
        t.mirror.sync = functools.partial(t.mirror.sync, budget=3000)
        app = MonitorApp(t.mirror.root, liveness="mtime",
                         notify_mode="off", mirror=t.mirror)
        async with app.run_test(size=(180, 50)) as pilot:
            synced = await _until(
                lambda: app.mirror.state() is not None
                and app.mirror.state().get("complete")
                and app.jobs and all(job.status_known for job in app.jobs)
                and any(j.label == "scan_running" and j.status.value == "running"
                        for j in app.jobs), 20, pilot)
            check("the sync completes with the running Job in the rows", synced, "")
            await pilot.pause(1.5)
            check("after the sync completes the selection is the running Job",
                  app.selected_label == "scan_running", f"{app.selected_label!r}")

    with _Remote() as t:
        _age_tree(t.root, 3600)
        _stamp(t.dirs["scan_running"] / "job.out", 5)
        _stamp(t.dirs["not_yet"] / "job.inp", 1)
        asyncio.run(drive(t))


def test_a_remote_warm_start_follows_the_sync_not_the_stale_mirror():
    print("\na remote root opened again over the mirror an earlier session left: "
          "the opening follows the first sync, not the stale mirror (#212)")
    import asyncio

    from chemchi.tui.app import MonitorApp

    async def drive(t, expect):
        t.mirror.root.mkdir(parents=True, exist_ok=True)
        app = MonitorApp(t.mirror.root, liveness="mtime",
                         notify_mode="off", mirror=t.mirror)
        async with app.run_test(size=(180, 50)) as pilot:
            synced = await _until(
                lambda: app.mirror.state() is not None
                and app.mirror.state().get("complete")
                and app.jobs and all(job.status_known for job in app.jobs)
                and any(j.label == expect and j.status.value == "running"
                        for j in app.jobs), 20, pilot)
            check("the sync completes with the expected running Job", synced, "")
            await pilot.pause(1.5)
            return app.selected_label

    with _Remote() as t:
        _age_tree(t.root, 3600)
        _stamp(t.dirs["scan_running"] / "job.out", 5)
        first = asyncio.run(drive(t, "scan_running"))
        check("the first session opens on scan_running", first == "scan_running",
              f"{first!r}")
        # Between the sessions scan_running went quiet on the remote and
        # opt_maxiter started: its log is in progress and fresh.
        _stamp(t.dirs["scan_running"] / "job.out", 3600)
        out = t.dirs["opt_maxiter"] / "job.out"
        out.write_text(out.read_text().replace(DONE, ""))
        _stamp(out, 1)
        second = asyncio.run(drive(t, "opt_maxiter"))
        check("the second session opens on the Job running now, opt_maxiter",
              second == "opt_maxiter", f"{second!r}")


def test_describe_refuses_a_remote_root():
    print("\ndescribe: a remote root is refused before ssh")
    with _Remote() as t:
        results = [run_chemchi(["--root", t.spec, "--liveness", "mtime",
                                "describe", "opt_done"])]
        check("a remote root is refused, naming the local-root rule",
              all(code == 2 and "works only on a local root" in err
                  and "cannot reach" not in err for code, out, err in results),
              f"{[(code, err) for code, out, err in results]}")


def test_describe_refuses_a_bad_point_and_a_remote_root():
    print("\ndescribe: an unreachable --point and a remote root are refused before work")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        root = base / "root"
        root.mkdir()
        code, out, err = new_smiles_job(root, "CCO", "ethanol")
        check("the ethanol job is written", code == 0, f"{code} {(out + err)!r}")
        code, out, err = run_chemchi([*describe_cli(root), "describe", "ethanol",
                                   "--point", "99"])
        check("an out-of-range --point exits 2", code == 2, f"{code} {(out + err)!r}")

    with _Remote() as t:
        results = []
        for argv in (["--root", t.spec, "--liveness", "mtime", "describe", "opt_done"],):
            results.append(run_chemchi(argv))
        check("a remote root is refused before ssh, naming the local-root rule",
              all(code == 2 and "works only on a local root" in err
                  and "cannot reach" not in err for code, out, err in results),
              f"{[(code, err) for code, out, err in results]}")

BLACK_BOX_TESTS = []

SLOW_TESTS = []

TESTS = [
    "test_a_failed_remote_sync_takes_the_status_line_once",
    "test_the_opening_follows_the_first_pass_on_a_remote_root",
    "test_a_remote_first_sync_in_several_calls_keeps_the_opening",
    "test_a_remote_warm_start_follows_the_sync_not_the_stale_mirror",
    "test_the_tui_refuses_to_delete_on_a_remote_root",
    "test_remote_helper_imports_only_the_standard_library",
    "test_the_remote_helper_answers_in_its_protocol",
    "test_a_remote_root_is_mirrored",
    "test_a_remote_root_knows_what_runs_there",
    "test_commands_answer_on_a_remote_root",
    "test_derive_clean_and_files_refuse_a_remote_root",
    "test_the_tui_watches_a_remote_root",
    "test_new_and_build_refuse_a_remote_root",
    "test_describe_refuses_a_remote_root",
    "test_describe_refuses_a_bad_point_and_a_remote_root",
]


if __name__ == "__main__":
    # A worker keeps the suite's shared temporary folder it was handed:
    # a second private one here would hide every fixture another worker
    # built.
    if os.environ.get("CHEMCHI_TEST_WORKER_CHANNEL"):
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    else:
        with suite_tmpdir():
            code = run_script(TESTS, sys.argv[1:], globals(), FAILURES,
                              SLOW_TESTS)
    raise SystemExit(code)
