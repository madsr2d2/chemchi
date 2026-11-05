"""Re-review reproductions for #358 at 50773b3: stops, status, and stale state."""
import json, os, signal, subprocess, sys, tempfile, time
from pathlib import Path
import test_orcamon as t
from review_358a import say, _plan_two_flexible, _jobs, frames, distinct_ensemble
from orcamon.core import explore
ONE={"smiles":"CC","charge":0,"unpaired":0}

def test_a_plan_docks_guests_on_the_hosts_lowest():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp); folder=_plan_two_flexible(root,20,3)
        for name in "AB":
            job=folder/"crest"/name
            base=(folder/"partners"/name/"job.xyz").read_text().splitlines()
            n=int(base[0]); text=""
            count=20 if name=="A" else 3
            for k in range(count):
                text+=f"{n}\n {-10+k*0.01:.8f}\n"
                for row in base[2:2+n]:
                    p=row.split(); text+=f"{p[0]} {float(p[1])+k:.8f} {p[2]} {p[3]}\n"
            (job/"crest_conformers.xyz").write_text(text)
        st=t._bench_arm_standins(root); x=t._route_xtb(root)
        with t._route_env(root,folder,root/"prepared"):
            c,o,e=t._route_plan_run(root,folder,st,x,"--conformers","4")
        host=(folder/"dock/g1/host.xyz").read_text().splitlines()[2].split()
        lowest=(folder/"crest/B/crest_conformers.xyz").read_text().splitlines()[2].split()
        second_line=int(lowest and (folder/"crest/B/crest_conformers.xyz").read_text().splitlines()[0])+2+2
        second=(folder/"crest/B/crest_conformers.xyz").read_text().splitlines()[second_line].split()
        say("--plan's g1 is the two-lowest pair", host[1:]==lowest[1:] or abs(float(host[1])-float(lowest[1]))<1e-6,
            f"{c}; jobs {_jobs(folder)}; g1 host {host}; B's lowest {lowest}; B's conformer 2 {second}")

def _slow_plan(root, folder, standins, slow, *extra):
    return subprocess.Popen(
        [sys.executable,"-c","import sys; from orcamon.cli import main; sys.exit(main(sys.argv[1:]))",
         "--root",str(root),"--liveness","mtime","--no-cache","explore",str(folder),"--plan",
         "--orca",str(standins["orca"]),"--xtb",str(slow),"--crest",str(standins["crest"]),"--cores","1",*extra],
        start_new_session=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)

def test_poses_over_a_running_docking():
    """--plan --poses N while a docking is running deletes the live job's folder."""
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        folder,_=t._plan_folder(root,[{"rank":1,"entry":t._explore_entry(False),"product":ONE}])
        st=t._bench_arm_standins(root); marker=root/"sleep"; marker.write_text("x")
        slow=t._plan_slow_xtb(root,marker)
        first=_slow_plan(root,folder,st,slow)
        try:
            d=time.time()+60
            while time.time()<d and not (root/"docking").exists(): time.sleep(.2)
            time.sleep(1)
            before=t._procs_under(folder)
            second=_slow_plan(root,folder,st,slow,"--poses","7")
            time.sleep(6)
            xtb=subprocess.run(["pgrep","-af","slow-xtb"],capture_output=True,text=True).stdout
            old=[p for p in xtb.splitlines() if str(root) in p]
            inode_gone=[]
            for row in old:
                pid=row.split()[0]
                try: inode_gone.append(os.readlink(f"/proc/{pid}/cwd"))
                except OSError: pass
            deleted=[c for c in inode_gone if c.endswith("(deleted)")]
            say("--poses over a running docking leaves the live job's folder", not deleted,
                f"cwd of the run's xtb processes: {inode_gone}; second's state {second.poll()}")
        finally:
            t._kill_under(folder)
            for p in (first,second):
                try: os.killpg(p.pid,signal.SIGKILL)
                except OSError: pass
            subprocess.run(["pkill","-f",str(root/"slow-xtb")])

def _prepare_two_dock_jobs(root, folder):
    """A pool of g1 and g2 jobs written, none run."""
    from orcamon.core import chain
    for name in ("g1","g2"):
        job=folder/"dock"/name; job.mkdir(parents=True)
        (job/"job.xtb").write_text("xtb dock host.xyz guest.xyz --gfn2 --nfinal 15 --chrg 0 --uhf 0\n")
        for f in ("host.xyz","guest.xyz"):
            (job/f).write_text("2\n0 1\nH 0 0 0\nH 0 0 0.74\n")

def test_a_stop_leaves_a_docking_it_did_not_start():
    """Gate 49: g2 was already running when --plan began; the plan is stopped while it waits on g1."""
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        folder,_=t._plan_folder(root,[{"rank":1,"entry":t._explore_entry(False),"product":ONE}])
        st=t._bench_arm_standins(root); marker=root/"sleep"; marker.write_text("x")
        slow=t._plan_slow_xtb(root,marker)
        _prepare_two_dock_jobs(root,folder)
        started=t._orcamon(["--root",str(root),"--liveness","mtime","--no-cache","run",str(folder/"dock/g2"),"--no-focus","--xtb",str(slow)])
        time.sleep(2)
        def g2_alive():
            for row in t._procs_under(folder/"dock/g2"):
                return True
            return False
        alive_before=g2_alive()
        proc=_slow_plan(root,folder,st,slow)
        try:
            time.sleep(8)
            ps_mid=[str(p) for p in t._procs_under(folder)]
            proc.terminate(); out=proc.communicate(timeout=40)[0]
            time.sleep(2)
            alive_after=g2_alive()
            say("the docking running before the plan outlives the plan's stop",
                alive_before and alive_after,
                f"run {started[0]} {(started[1]+started[2])[:200]}; before {alive_before}, after {alive_after}; exit {proc.returncode}; mid {ps_mid}; {out[-300:]}")
        finally:
            t._kill_under(folder)
            try: os.killpg(proc.pid,signal.SIGKILL)
            except OSError: pass

def test_a_stopped_job_does_not_read_running():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        folder,plan,st,xtb=t._route_folder(root,[{"rank":1,"entry":t._explore_entry(False),"product":ONE}],poses=[t._bench_pair_at(2.0)])
        name=explore.scan_folder_name(plan["scans"][0])
        modes={explore.scan_folder_name(s):"last" for s in plan["scans"]}; modes[name]="interior"
        prepared=t._route_prepare(root,folder,plan,modes)
        try:
            with t._route_env(root,folder,prepared,modes):
                marker=root/"orca-sleep.marker"
                env={**os.environ,"ORCAMON_TEST_SLEEP":"1","ORCAMON_TEST_SLEEP_MARKER":str(marker)}
                p=t._start_route(root,folder,st,xtb,env)
                job=folder/"scans"/name/"ts-active"/"job.inp"
                d=time.time()+120
                while time.time()<d and not (job.is_file() and marker.is_file()): time.sleep(.2)
                time.sleep(.5); p.terminate(); p.communicate(timeout=40); time.sleep(3)
                left=[x for x in t._procs_under(folder) if "orca" in x[2]]
                show=subprocess.run([sys.executable,"-c","import sys; from orcamon.cli import main; sys.exit(main(sys.argv[1:]))","--root",str(root),"--no-cache","show",str(folder/"scans"/name/"ts-active")],capture_output=True,text=True)
                c,o,e=t._explore(root,folder,"--status","--json")
            doc=json.loads((folder/"candidates.json").read_text())
            row=explore.read_status(folder,doc)["candidates"][0]
            head=[l for l in show.stdout.splitlines() if "tatus" in l or "stopped" in l or "running" in l][:3]
            say("after a stop, nothing running, --status doesn't read running", row["stage"]!="running",
                f"left {left}; stage {row['stage']}; show: {head or show.stdout[:200]}")
            print("     show status line:",head or show.stdout[:200])
        finally:
            t._kill_under(folder)

def test_a_killed_optts_reads_job_failed():
    """A job killed by the OS writes no error line: every guess dead, nothing alive."""
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        folder,plan,st,xtb=t._route_folder(root,[{"rank":1,"entry":t._explore_entry(False),"product":ONE}],poses=[t._bench_pair_at(2.0)])
        for scan in plan["scans"]:
            n=explore.scan_folder_name(scan)
            (folder/"scans"/n/"scan").mkdir(parents=True,exist_ok=True)
            (folder/"scans"/n/"scan"/"job.out").write_text("normal termination of xtb\n")
            (folder/"scans"/n/"ts-active").mkdir(exist_ok=True)
            (folder/"scans"/n/"ts-active"/"job.out").write_text("                                 * O   R   C   A *\nGEOMETRY OPTIMIZATION CYCLE   3\n")
            os.utime(folder/"scans"/n/"ts-active"/"job.out",(1,1))
        doc=json.loads((folder/"candidates.json").read_text())
        row=explore.read_status(folder,doc)["candidates"][0]
        say("a killed OptTS, no process, isn't running", row["stage"]=="job failed",f"stage {row['stage']}")

def test_dropped_scans_saddle_is_under_no_old_rank():
    """Gates 37 and 43 together: a narrower re-propose drops a finished scan from the plan and its set left the document."""
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        folder,plan,st,xtb=t._route_folder(root,[{"rank":1,"entry":t._explore_entry(False),"product":ONE},{"rank":2,"entry":t._explore_entry(True),"product":ONE}],poses=[t._bench_pair_at(2.0)])
        doc=json.loads((folder/"candidates.json").read_text())
        first=plan["scans"][0]; name=explore.scan_folder_name(first)
        t._route_saddle(folder,name,t._bench_pair_atoms(2.10),t._bench_pair_atoms(1.40))
        (folder/"scans"/name/"answer.json").write_text(json.dumps({"answer":1,"atoms":[],"changes":[],"set":[{"kind":"formed","atoms":[["A",9],["B",9]]}]}))
        rec=json.loads((folder/"scans"/name/"saddle.json").read_text()); rec["answer"]=1; (folder/"scans"/name/"saddle.json").write_text(json.dumps(rec))
        plan2=json.loads(json.dumps(plan)); plan2["scans"]=[s for s in plan["scans"] if explore.scan_folder_name(s)!=name]
        explore.write_plan(folder,plan2)
        saddles=explore.read_saddles(folder)
        tab=explore.render_route_table(doc,plan2,saddles,folder) if False else None
        ranks=explore.answer_ranks(folder,doc,plan2["scans"])
        import inspect
        sig=inspect.signature(explore.render_route_table)
        print("     render signature:",sig)
        c,o,e=t._explore(root,folder,"--status")
        text=(folder/"explore.md").read_text() if (folder/"explore.md").exists() else ""
        rows=[l for l in text.splitlines() if l.startswith("| ") and name in l or "c1 " in l]
        print("     rows:",rows[:4])
        status=explore.read_status(folder,doc)
        cand=status["candidates"][0]
        say("a saddle whose scan left the plan and set left the document is under no Candidate",
            not (cand["saddles"] if isinstance(cand.get("saddles"),int) else len(cand.get("saddles") or [])),
            f"c1 row {cand}")

def test_status_time_with_real_sets():
    """--status with sets on disk and a real pool: every Candidate against every scan."""
    from orcamon.core import bondset
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        folder,plan,st,xtb=t._route_folder(root,[{"rank":1,"entry":t._explore_entry(False),"product":ONE}],poses=[t._bench_pair_at(2.0)])
        doc=json.loads((folder/"candidates.json").read_text())
        base=doc["candidates"][0]
        set_text=None
        p=folder/"c1"/"set.json"
        assert p.is_file(), "no c1 set"
        set_text=p.read_text()
        N,SC=(int(os.environ.get("RR_C","270")),int(os.environ.get("RR_S","600")))
        doc["candidates"]=[{**json.loads(json.dumps(base)),"rank":k+1} for k in range(N)]
        for k in range(N):
            (folder/f"c{k+1}").mkdir(exist_ok=True); (folder/f"c{k+1}"/"set.json").write_text(set_text)
        for k in range(44):
            t._xtb_dock_job(folder/"dock",k+2,[(-41.0-0.01*k,t._bench_pair_at(2.0+0.01*k))])
        (folder/"candidates.json").write_text(json.dumps(doc))
        scans=[{**plan["scans"][0],"pose":1+k%45,"bonds":[[k,k+1]],"answer":1} for k in range(SC)]
        plan2={**plan,"scans":scans}; explore.write_plan(folder,plan2)
        s=time.time(); explore.read_status(folder,doc); d=time.time()-s
        say(f"--status on {N} Candidates and {SC} scans stays near a second", d<5, f"{d:.1f} s")
        print(f"     took {d:.1f} s for {N}x{SC}")

if __name__=="__main__":
    names=sys.argv[1:] or [k for k in list(globals()) if k.startswith("test_")]
    for n in names:
        try: globals()[n]()
        except Exception as exc:
            import traceback; print("ERROR",n,repr(exc)); traceback.print_exc(limit=5)
