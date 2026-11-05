"""Re-review reproductions for #358 at 50773b3: the table's rank, read-only pool, stop and show."""
import json, os, signal, subprocess, sys, tempfile, time
from pathlib import Path
import test_orcamon as t
from review_358a import say
from orcamon.core import explore
ONE={"smiles":"CC","charge":0,"unpaired":0}

def test_table_of_a_dropped_scan_with_a_gone_set():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        folder,plan,st,xtb=t._route_folder(root,[{"rank":1,"entry":t._explore_entry(False),"product":ONE},{"rank":2,"entry":t._explore_entry(True),"product":ONE}],poses=[t._bench_pair_at(2.0)])
        doc=json.loads((folder/"candidates.json").read_text())
        name=explore.scan_folder_name(plan["scans"][0])
        t._route_saddle(folder,name,t._bench_pair_atoms(2.10),t._bench_pair_atoms(1.40))
        (folder/"scans"/name/"answer.json").write_text(json.dumps({"answer":1,"atoms":[],"changes":[],"set":[{"kind":"formed","atoms":[["A",9],["B",9]]}]}))
        rec=json.loads((folder/"scans"/name/"saddle.json").read_text()); rec["answer"]=1; (folder/"scans"/name/"saddle.json").write_text(json.dumps(rec))
        # in the plan: reads no Candidate (gate 43).
        inplan=explore.render_route_table(doc,plan,explore.read_saddles(folder),tree=folder)
        plan2={**plan,"scans":[s for s in plan["scans"] if explore.scan_folder_name(s)!=name]}
        out=explore.render_route_table(doc,plan2,explore.read_saddles(folder),tree=folder)
        row=lambda text:[l for l in text.splitlines() if l.startswith("| ") and "/ts" in l or (l.startswith("| ") and name in l)]
        a,b=row(inplan),row(out)
        say("a dropped scan's saddle with a gone set reads under no Candidate, as it does in the plan",
            not any("| c1 |" in l for l in b), f"in plan {a[:1]}; dropped {b[:1]}")

def test_a_read_only_pool_is_readable():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        t._xtb_dock_job(root/"dock",1,[(-41.0,t._bench_pair_at(2.0))])
        (root/"dock").chmod(0o555)
        try:
            r=t._orcamon(["--root",str(root),"--no-cache","geom",str(root/"dock"),"--point","1"])
            r2=t._orcamon(["--root",str(root),"--no-cache","energies",str(root/"dock")])
        finally:
            (root/"dock").chmod(0o755)
        say("geom --point on a read-only pool", r[0]==0, f"{r[0]} {(r[1]+r[2])[-300:]}")
        say("energies on a read-only pool", r2[0]==0, f"{r2[0]} {(r2[1]+r2[2])[-300:]}")

def test_show_after_a_stop_compared():
    code=None
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        folder,plan,st,xtb=t._route_folder(root,[{"rank":1,"entry":t._explore_entry(False),"product":ONE}],poses=[t._bench_pair_at(2.0)])
        name=explore.scan_folder_name(plan["scans"][0])
        modes={explore.scan_folder_name(s):"last" for s in plan["scans"]}; modes[name]="interior"
        prepared=t._route_prepare(root,folder,plan,modes)
        job_dir=folder/"scans"/name/"ts-active"
        try:
            with t._route_env(root,folder,prepared,modes):
                marker=root/"orca-sleep.marker"
                env={**os.environ,"ORCAMON_TEST_SLEEP":"1","ORCAMON_TEST_SLEEP_MARKER":str(marker)}
                p=t._start_route(root,folder,st,xtb,env)
                d=time.time()+120
                while time.time()<d and not ((job_dir/"job.inp").is_file() and marker.is_file()): time.sleep(.2)
                time.sleep(.5); p.terminate(); p.communicate(timeout=40); time.sleep(3)
                for mode in ("mtime","process","auto"):
                    r=t._orcamon(["--root",str(root),"--liveness",mode,"--no-cache","show",str(job_dir)])
                    print("     liveness",mode,":",[l for l in (r[1]+r[2]).splitlines() if any(w in l for w in ("running","stopped","killed","finished","ended"))][:3])
                left=[x for x in t._procs_under(folder)]
                print("     under folder:",left)
                print("     job.out tail:",(job_dir/"job.out").read_text()[-200:] if (job_dir/"job.out").exists() else None)
                print("     files:",sorted(p.name for p in job_dir.iterdir()))
        finally:
            t._kill_under(folder)

if __name__=="__main__":
    names=sys.argv[1:] or [k for k in list(globals()) if k.startswith("test_")]
    for n in names:
        try: globals()[n]()
        except Exception as exc:
            import traceback; print("ERROR",n,repr(exc)); traceback.print_exc(limit=5)
