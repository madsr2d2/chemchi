"""Re-review reproductions for #358 at 50773b3, docking inputs. Each prints PASS/FAIL."""
import json, os, sys, tempfile, subprocess, stat
from pathlib import Path
import test_orcamon as t
from test_monitor import CREST_CONFORMERS_XYZ
from orcamon.core import explore

def say(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"\n     {detail}"))

def frames(text):
    lines = text.splitlines(); out=[]; i=0
    while i < len(lines):
        n=int(lines[i]); out.append([l.split() for l in lines[i+2:i+2+n]]); i+=n+2
    return out

def coords(path):
    return frames(Path(path).read_text())[0]

def distinct_ensemble(path, count=4):
    """A CREST ensemble whose conformers differ, by shifting x."""
    base = frames(CREST_CONFORMERS_XYZ)[0]
    text=""
    for k in range(count):
        text += f"{len(base)}\n  {-10.0+k*0.01:.8f}\n"
        for row in base:
            text += f"{row[0]} {float(row[1])+k:.8f} {row[2]} {row[3]}\n"
    (path/"crest_conformers.xyz").write_text(text)

def test_guest_jobs_dock_on_the_hosts_lowest():
    with t._Tree() as tr:
        host=tr.root/"host"; guest=tr.root/"guest"
        t._dock_guest(host); t._dock_guest(guest)
        distinct_ensemble(host); distinct_ensemble(guest)
        code,out,err=tr.run("dock","host","guest","--guest-points","1,2,3","--host-points","2,3","--no-focus","--draft",str(tr.root/"dock"))
        lowest=frames((host/"crest_conformers.xyz").read_text())[0]
        second=frames((host/"crest_conformers.xyz").read_text())[1]
        g1=coords(tr.root/"dock/g1/host.xyz")
        same=lambda a,b: all(abs(float(x[1])-float(y[1]))<1e-6 for x,y in zip(a,b))
        say("g1 docks on the host's lowest conformer", code==0 and same(g1,lowest),
            f"code {code}; g1 host x0 {g1[0][1]}, lowest x0 {lowest[0][1]}, second x0 {second[0][1]}; same as second: {same(g1,second)}")

def test_host_point_writes_only_guest_jobs():
    with t._Tree() as tr:
        host=tr.root/"host"; guest=tr.root/"guest"
        t._dock_guest(host); t._dock_guest(guest)
        distinct_ensemble(host)
        code,out,err=tr.run("dock","host","guest","--host-point","2","--guest-points","1","--no-focus","--draft",str(tr.root/"dock"))
        names=sorted(p.name for p in (tr.root/"dock").iterdir())
        say("--host-point 2 writes g1 only", names==["g1"], f"{code} {names} {err[:200]}")

def test_a_host_opt_job_writes_only_guest_jobs():
    with t._Tree() as tr:
        host=tr.root/"host"; guest=tr.root/"guest"
        t._dock_host(host); t._dock_guest(guest)
        code,out,err=tr.run("dock","host","guest","--guest-points","1","--no-focus","--draft",str(tr.root/"dock"))
        names=sorted(p.name for p in (tr.root/"dock").iterdir())
        say("an Opt host writes g1 only", names==["g1"], f"{code} {names} {err[:200]}")

def test_no_guest_points_takes_the_lowest():
    with t._Tree() as tr:
        host=tr.root/"host"; guest=tr.root/"guest"
        t._dock_host(host); t._dock_guest(guest)
        distinct_ensemble(guest)
        code,out,err=tr.run("dock","host","guest","--no-focus","--draft",str(tr.root/"dock"))
        names=sorted(p.name for p in (tr.root/"dock").iterdir())
        lowest=frames((guest/"crest_conformers.xyz").read_text())[0]
        j=tr.root/"dock"/names[0]/"guest.xyz"
        got=coords(j)
        say("a CREST guest with no --guest-points docks conformer 1 as g1",
            names==["g1"] and abs(float(got[0][1])-float(lowest[0][1]))<1e-6,
            f"{names}, guest x0 {got[0][1]}, lowest x0 {lowest[0][1]}")

def _plan_two_flexible(root, a=20, b=3):
    folder = root/"reaction"
    (folder/"partners").mkdir(parents=True)
    for smiles,name in (("OCc1ccccc1","partners/A"),("OCCC","partners/B")):
        w=t._new_smiles_job(folder,smiles,name); assert w[0]==0,w
    p=t._propose_enumerate(folder,"--atoms","a0","b0",out="candidates.json"); assert p[0]==0,p
    screen=t._screen_standin(root,{})
    with t._screen_env(root):
        c,o,e=t._explore(root,folder,"--screen","--solvent","none","--xtb",str(screen),"--cores","1")
    assert c==0,(o,e)
    d=json.loads((folder/"candidates.json").read_text())
    d["ceiling"]=250.0
    for cand in d["candidates"]:
        cand["screen"]["above_ceiling"]=None; cand["screen"]["product_energy_kj"]=-40.0
    (folder/"candidates.json").write_text(json.dumps(d,indent=1))
    for name,n in (("A",a),("B",b)):
        job=t._crest_job(folder,f"crest/{name}")
        g=(folder/"partners"/name/"job.xyz").read_text()
        (job/"crest_best.xyz").write_text(g); (job/"crest_conformers.xyz").write_text(g*n)
    return folder

def _jobs(folder):
    return sorted((p.name for p in (folder/"dock").iterdir() if p.is_dir()), key=lambda s:(s[0],int(s[1:])))

def test_added_jobs_keep_the_dockings_poses():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp); folder=_plan_two_flexible(root)
        st=t._bench_arm_standins(root); x=t._route_xtb(root)
        with t._route_env(root,folder,root/"prepared"):
            c1,o1,e1=t._route_plan_run(root,folder,st,x,"--conformers","2","--poses","7")
            c2,o2,e2=t._route_plan_run(root,folder,st,x,"--conformers","4")
        rows={j:(folder/"dock"/j/"job.xtb").read_text().splitlines()[-1] for j in _jobs(folder)}
        n={j:l.split("--nfinal")[1].split()[0] for j,l in rows.items()}
        say("jobs added to a --poses 7 docking keep --nfinal 7", set(n.values())=={"7"}, f"{c1} {c2} {n} {(o2+e2)[-200:]}")

def test_a_lower_conformer_cap_docks_nothing_new():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp); folder=_plan_two_flexible(root)
        st=t._bench_arm_standins(root); x=t._route_xtb(root)
        with t._route_env(root,folder,root/"prepared"):
            c1,o1,e1=t._route_plan_run(root,folder,st,x,"--conformers","10")
            before=_jobs(folder)
            c2,o2,e2=t._route_plan_run(root,folder,st,x,"--conformers","5")
            after=_jobs(folder)
        pose_jobs={p["label"].split(" · ")[0] for p in json.loads((folder/"plan.json").read_text())["poses"]}
        say("a lower --conformers starts no new docking", after==before, f"{c1} {c2} before {before}, after {after}; new {sorted(set(after)-set(before))}; pool conformers {len(pose_jobs)}")

def test_a_failed_plan_keeps_its_conformer_cap():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp); folder=_plan_two_flexible(root)
        st=t._bench_arm_standins(root)
        marker=root/"die"; marker.write_text("x")
        dying=t._dying_xtb(root,marker)
        with t._route_env(root,folder,root/"prepared"):
            c1,o1,e1=t._route_plan_run(root,folder,st,dying,"--conformers","4")
            marker.unlink()
            c2,o2,e2=t._route_plan_run(root,folder,st,dying)
        got=_jobs(folder)
        say("the --plan after a dead --conformers 4 docks at the cap it was given",
            len(got)<=6, f"{c1} {c2} {got}")

def test_reading_a_read_only_docking():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        t._xtb_dock_job(root/"dock",1,[(-41.0,t._bench_pair_at(2.0))])
        (root/"dock").chmod(0o555); (root/"dock/g1").chmod(0o555)
        try:
            r=t._orcamon(["--root",str(root),"--no-cache","geom","dock/g1","--point","1"])
            r2=t._orcamon(["--root",str(root),"--no-cache","show","dock/g1"])
        finally:
            (root/"dock").chmod(0o755); (root/"dock/g1").chmod(0o755)
        say("geom --point reads a read-only docking", r[0]==0, f"{r[0]} {(r[1]+r[2])[-300:]}")
        say("show reads a read-only docking", r2[0]==0, f"{r2[0]} {(r2[1]+r2[2])[-300:]}")

def test_reading_one_job_writes_no_pool_in_it():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        t._xtb_dock_job(root/"dock",1,[(-41.0,t._bench_pair_at(2.0))])
        r=t._orcamon(["--root",str(root),"--no-cache","show","dock/g1"])
        say("show on one job writes nothing into it", not (root/"dock/g1/pool.json").exists(), f"{r[0]}, g1 holds {sorted(p.name for p in (root/'dock/g1').iterdir())}")

if __name__=="__main__":
    names=sys.argv[1:] or [k for k in list(globals()) if k.startswith("test_")]
    for n in names:
        try:
            globals()[n]()
        except Exception as exc:
            import traceback; print("ERROR",n,repr(exc)); traceback.print_exc(limit=4)
