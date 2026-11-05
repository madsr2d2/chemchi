"""Re-review reproductions for #358 at 50773b3: a stale set, and a kept scan whose set has gone."""
import json, os, sys, tempfile
from pathlib import Path
import test_orcamon as t
from review_358a import say
from orcamon.core import explore
ONE={"smiles":"CC","charge":0,"unpaired":0}

def test_a_stale_rank_set_shares_no_scan():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        folder,plan,st,xtb=t._route_folder(root,[{"rank":1,"entry":t._explore_entry(False),"product":ONE}],poses=[t._bench_pair_at(2.0)])
        doc=json.loads((folder/"candidates.json").read_text())
        base=doc["candidates"][0]
        # A re-propose renumbered: a new c2, above the ceiling so never given a set, finds the old c2's set.
        new={**json.loads(json.dumps(base)),"rank":2,"changes":[{"kind":"formed","atoms":[["A",9],["B",9]]}]}
        new["screen"]={**(new.get("screen") or {}),"above_ceiling":True}
        doc["candidates"].append(new)
        (folder/"c2").mkdir(exist_ok=True)
        (folder/"c2"/"set.json").write_text((folder/"c1"/"set.json").read_text())
        (folder/"candidates.json").write_text(json.dumps(doc))
        rows={r["rank"]:r for r in explore.read_status(folder,doc)["candidates"]}
        say("a Candidate's stale rank-numbered set gives it no scan", rows[2]["scans"]==0,
            f"c2 stage {rows[2]['stage']}, scans {rows[2]['scans']}")

if __name__=="__main__":
    for n in sys.argv[1:] or [k for k in list(globals()) if k.startswith("test_")]:
        globals()[n]()
