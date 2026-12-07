"""Priority-ordered Driver sets and resumable wave-based adaptive early
stopping (`pot_priority` and `pot_step_route`)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import FAILURES, check, run_script, suite_tmpdir

from chemchi.core import pot_priority as expriority
from chemchi.core import pot_step_route as exroute
from chemchi.core import pot_runtime as exruntime
from chemchi.core.candidates import Candidates, as_candidates
from chemchi.core.pot_records import Plan, Reference
from chemchi.core.units import EH_TO_KJ_PER_MOL


def _two_partner_doc() -> Candidates:
    """Minimal synthetic two-partner document with a C=O carbonyl on A and
    an O-H / C-C scaffold on B so prep cost, neutrality and role matching can
    all be exercised deterministically."""
    return as_candidates({
        "schema": 1,
        "partners": [
            {"label": "A", "elements": ["C", "O", "C"],
             "bonds": [[0, 1], [0, 2]], "smiles": "CC=O"},
            {"label": "B", "elements": ["O", "H", "C", "C"],
             "bonds": [[0, 1], [0, 2], [2, 3]], "smiles": "CCO"},
        ],
        "candidates": [
            # c1: nucleophile O(B:0) attacks carbonyl C(A:0), breaks C=O pi (WBO 1.8), neutral product
            {"rank": 1,
             "changes": [{"atoms": [["A", 0], ["B", 0]], "kind": "formed"},
                         {"atoms": [["A", 0], ["A", 1]], "kind": "broken"}],
             "products": [{"smiles": "CC(O)OCC", "charge": 0, "unpaired": 0}]},
            # c2: non-role-matched C(A:2)-C(B:3), breaks C-C sigma (WBO 1.0), zwitterionic product
            {"rank": 2,
             "changes": [{"atoms": [["A", 2], ["B", 3]], "kind": "formed"},
                         {"atoms": [["B", 2], ["B", 3]], "kind": "broken"}],
             "products": [{"smiles": "[CH2+]", "charge": 1, "unpaired": 0},
                          {"smiles": "[CH2-]", "charge": -1, "unpaired": 0}]},
            # c3: H transfer O-H(B) -> O(A:1), neutral product
            {"rank": 3,
             "changes": [{"atoms": [["B", 1], ["A", 1]], "kind": "formed"},
                         {"atoms": [["B", 0], ["B", 1]], "kind": "broken"}],
             "products": [{"smiles": "CC=O", "charge": 0, "unpaired": 0}]},
        ],
    })


def test_priority_scores_rank_pi_neutral_role_match_above_cc_zwitterion():
    print("\npriority: pi-reduction + neutral + role-matched outranks C-C sigma + zwitterion")
    doc = _two_partner_doc()
    orders = {"A": {(0, 1): 1.85, (0, 2): 1.0}, "B": {(0, 1): 0.92, (0, 2): 0.95, (2, 3): 1.0}}
    sites = {
        "A": [{"name": "0", "atoms": [0], "roles": ["electrophile"], "group": "aldehyde"},
              {"name": "1", "atoms": [1], "roles": ["H acceptor"], "group": "aldehyde"}],
        "B": [{"name": "0", "atoms": [0], "roles": ["nucleophile", "H acceptor"], "group": "alcohol"}],
    }
    ctx = expriority.PriorityContext(orders=orders, shared={}, sites=sites)
    scores = expriority.priority_scores(doc, [1, 2, 3], ctx)
    check("role-matched neutral pi-breaking c1 beats C-C zwitterion c2",
          scores[1] > scores[2], f"{scores}")
    check("role-matched neutral H-transfer c3 beats C-C zwitterion c2",
          scores[3] > scores[2], f"{scores}")


def test_steric_hinge_ignores_benign_ec_and_penalises_clashing_ec():
    print("\npriority: steric hinge ignores <=25 kJ/mol and penalises >25 kJ/mol or strained")
    doc = _two_partner_doc()
    orders = {"A": {(0, 1): 1.85, (0, 2): 1.0}, "B": {(0, 1): 0.92, (0, 2): 0.95, (2, 3): 1.0}}
    ref = Reference(level="GFN2-xTB", solvent=None, partners=[], energy_eh=-10.0)
    benign_e = -10.0 + 10.0 / EH_TO_KJ_PER_MOL
    clash_e = -10.0 + 75.0 / EH_TO_KJ_PER_MOL
    base = expriority.priority_scores(
        doc, [1, 2], expriority.PriorityContext(orders=orders, shared={}, sites={}))
    with_benign = expriority.priority_scores(
        doc, [1, 2], expriority.PriorityContext(
            orders=orders, shared={}, sites={},
            aligned=[{"answer": 1, "energy_eh": benign_e, "strained": False}],
            reference=ref))
    with_clash = expriority.priority_scores(
        doc, [1, 2], expriority.PriorityContext(
            orders=orders, shared={}, sites={},
            aligned=[{"answer": 1, "energy_eh": clash_e, "strained": True}],
            reference=ref))
    check("benign +10 kJ/mol EC applies zero penalty",
          abs(with_benign[1] - base[1]) < 1e-9, f"{base} vs {with_benign}")
    check("clashing +75 kJ/mol strained EC penalises by 0.75 (0.50 clash + 0.25 strained)",
          abs((base[1] - with_clash[1]) - 0.75) < 1e-6, f"{base} vs {with_clash}")


def test_order_grids_groups_starts_of_each_driver_set_in_priority_order():
    print("\npriority: order_grids places highest-scoring Driver set first and keeps starts grouped")
    doc = _two_partner_doc()
    orders = {"A": {(0, 1): 1.85, (0, 2): 1.0}, "B": {(0, 1): 0.92, (0, 2): 0.95, (2, 3): 1.0}}
    sites = {
        "A": [{"name": "0", "atoms": [0], "roles": ["electrophile"], "group": "aldehyde"}],
        "B": [{"name": "0", "atoms": [0], "roles": ["nucleophile"], "group": "alcohol"}],
    }
    grids = [
        {"name": "g2a", "answer": 2},
        {"name": "g2b", "answer": 2},
        {"name": "g1a", "answer": 1},
        {"name": "g1b", "answer": 1},
    ]
    ordered = expriority.order_grids(
        doc, grids, expriority.PriorityContext(orders=orders, shared={}, sites=sites))
    check("c1's two starts come before c2's two starts",
          [g["name"] for g in ordered] == ["g1a", "g1b", "g2a", "g2b"],
          f"{[g['name'] for g in ordered]}")


def test_continuous_queue_early_stops_on_dry_streak_and_resets_on_new_basin():
    print("\n#662: continuous queue prioritises in-flight work, resets on new basin, and early-stops on dry streak")
    import json
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        n_sets = 30
        doc = as_candidates({
            "schema": 1,
            "partners": [{"label": "A", "elements": ["C", "O"], "bonds": [[0, 1]], "smiles": "C=O"}],
            "candidates": [{"rank": i, "changes": [], "products": []} for i in range(1, n_sets + 1)],
        })
        grids = [{"name": f"g{i}", "folder": f"g{i}", "answer": i, "start": "s1",
                  "axes": [], "atoms": [0, 1], "changes": [], "consequences": []}
                 for i in range(1, n_sets + 1)]
        ref = Reference(level="GFN2-xTB", solvent=None, partners=[], energy_eh=-20.0)

        def write_verified_first_step(name: str, rank: int) -> None:
            folder = tree / "grids" / name
            irc = folder / "irc"
            irc.mkdir(parents=True, exist_ok=True)
            (irc / "minF.xtbopt.xyz").write_text("2\nenergy: -20.0\nC 0 0 0\nO 0 0 1.2\n")
            (irc / "minB.xtbopt.xyz").write_text("2\nenergy: -20.01\nC 0 0 0\nO 0 0 3.0\n")
            (folder / "grid.json").write_text(json.dumps({
                "schema": 1, "name": name, "start": "s1",
                "saddle": {
                    "scan": name, "kind": "grid", "answer": rank,
                    "job": f"grids/{name}/full", "energy_eh": -19.97,
                    "imaginary": -450.0, "imaginary_modes": [-450.0],
                    "height_kj": 78.8, "verified": True, "no_irc": False,
                    "reaction": {"formed": [], "broken": [["C", "O"]]},
                    "ends": {"rc": f"grids/{name}/irc/minF.xtbopt",
                             "pc": f"grids/{name}/irc/minB.xtbopt"},
                    "rc_energy_eh": -20.0, "pc_energy_eh": -20.01,
                    "barrier_kj": 78.8,
                },
            }))

        events: list[tuple[str, str]] = []
        plan = Plan(candidates=[], solvent=None, ceiling=150.0, starts=1, pool={},
                    poses=[], aligned=[], grids=grids, conformers=None, crest={})
        run = exroute._RouteRun(exroute.RouteInputs(
            arm=exruntime.Arm(None, {}), tree=tree, env={}, document=doc,
            plan=plan, binaries={}, cores=1, no_early_stop=False))

        def fake_prepare():
            run.entries, run.reference = list(grids), ref

        def fake_grid(entry):
            name = entry["folder"]
            events.append(("scan", name))
            run.grid_data[name] = {
                "computed": 1, "not_computed": 0, "e_stop": None,
                "guesses": [{"point": [0, 1], "barrier": 80.0, "above_ceiling": False}],
                "guess": [0, 1], "path": [], "above_ceiling": False, "failed": False,
            }

        def fake_stages(name, _threads, _budget):
            events.append(("optts", name))
            if name == "g6":
                with run.passes_lock:
                    run.passes.append(exroute.Pass(
                        scan=name, kind="grid", answer=6,
                        energy_eh=-19.97, imaginary=-450.0,
                        imaginary_modes=[-450.0], pairs=[],
                        start="guess", attempt=1))

        def fake_irc(pass_record, _threads, _budget):
            events.append(("irc", pass_record.scan or ""))
            if pass_record.scan == "g6":
                write_verified_first_step("g6", 6)

        run._prepare = fake_prepare  # type: ignore[method-assign]
        run._finish = lambda: None  # type: ignore[method-assign]
        run.run_grid = fake_grid  # type: ignore[method-assign]
        run.run_stages = fake_stages  # type: ignore[method-assign]
        run.run_irc = fake_irc  # type: ignore[method-assign]
        result = run.run()

        # g6 (index 5) yields a verified first-step basin -> dry_streak resets to 0;
        # sets g7..g26 (20 sets) are dry -> early stop triggers at ran=26.
        check("g6 basin reset delays dry-streak cutoff to 26 of 30 sets",
              result.get("early_stopped") == {"ran": 26, "total": 30, "basins": 1, "dry": 20}
              and len(run.ran_scans) == 26
              and any("early stop: ran 26 of 30 Driver sets" in n for n in result["notes"]),
              f"early_stopped={result.get('early_stopped')} ran={len(run.ran_scans)}")
        # With cores=1, each scan's OptTS/IRC finishes before the next scan starts.
        g6_idx = events.index(("scan", "g6"))
        check("in-flight OptTS and IRC for g6 finish before g7 scan starts",
              events[g6_idx:g6_idx + 3] == [("scan", "g6"), ("optts", "g6"), ("irc", "g6")]
              and events[g6_idx + 3] == ("scan", "g7"),
              f"events around g6={events[g6_idx:g6_idx + 4]}")

        # Resuming with --no-early-stop finishes all 30 Driver sets cleanly.
        resumed = exroute._RouteRun(exroute.RouteInputs(
            arm=exruntime.Arm(None, {}), tree=tree, env={}, document=doc,
            plan=plan, binaries={}, cores=1, no_early_stop=True))
        resumed._prepare = lambda: setattr(resumed, "entries", list(grids)) or setattr(resumed, "reference", ref)  # type: ignore[method-assign]
        resumed._finish = lambda: None  # type: ignore[method-assign]
        resumed.run_grid = lambda e: resumed.grid_data.__setitem__(e["folder"], {"computed": 1, "not_computed": 0, "e_stop": None, "guesses": [], "guess": None, "path": [], "above_ceiling": False, "failed": False})  # type: ignore[method-assign]
        res_out = resumed.run()
        check("--no-early-stop resume runs all 30 Driver sets without early_stopped",
              "early_stopped" not in res_out and len(resumed.ran_scans) == 30,
              f"ran={len(resumed.ran_scans)} keys={list(res_out)}")


def test_long_donor_is_scoped_and_idempotent():
    print("\n#662: long-donor is scoped and idempotent in continuous scheduling")
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        n_sets = 10
        doc = as_candidates({
            "schema": 1,
            "partners": [{"label": "A", "elements": ["C", "O"], "bonds": [[0, 1]], "smiles": "C=O"}],
            "candidates": [{"rank": i, "changes": [], "products": []} for i in range(1, n_sets + 1)],
        })
        h_axis = {"begin": 2.4, "end": 1.0, "points": 5,
                  "donor": {"begin": 1.0, "end": 1.6}}
        grids = [{"name": f"g{i}", "folder": f"g{i}", "answer": i, "start": "s1",
                  "axes": [h_axis], "atoms": [0, 1], "changes": [], "consequences": []}
                 for i in range(1, n_sets + 1)]
        plan = Plan(candidates=[], solvent=None, ceiling=150.0, starts=1, pool={},
                    poses=[], aligned=[], grids=grids, conformers=None, crest={})
        run = exroute._RouteRun(exroute.RouteInputs(
            arm=exruntime.Arm(None, {}), tree=tree, env={}, document=doc,
            plan=plan, binaries={}, cores=8, no_early_stop=False))
        run.entries = list(grids)
        run.starts = {"s1": exroute._Begin((("C", 0.0, 0.0, 0.0), ("O", 1.2, 0.0, 0.0)), "s1")}

        ld_calls: list[str] = []

        def fake_scan(grid, folder, axes, pose):
            ld_calls.append(grid["folder"])
            return [{"point": (0, 1), "path": [(0, 0), (0, 1)], "energy": -1.0,
                     "atoms": list(pose.atoms), "barrier": 50.0,
                     "above_ceiling": False, "base": folder}], {}

        run._scan_grid = fake_scan  # type: ignore[method-assign]
        run.guesses["g1"] = [{"point": (0, 1), "barrier": 50.0, "above_ceiling": False,
                              "base": tree / "grids" / "g1"}]
        run.guesses["g2"] = [{"point": (0, 1), "barrier": 50.0, "above_ceiling": False,
                              "base": tree / "grids" / "g2"}]

        check("g1 wants long-donor before it has run",
              run._wants_long_donor("g1"))
        run._long_donor_scan("g1")
        run.long_donor_done.add("g1")
        check("g1 does not want long-donor again after long_donor_done marks it",
              not run._wants_long_donor("g1"))
        # Calling _long_donor_scan directly a second time on g1 is idempotent.
        run._long_donor_scan("g1")
        check("_long_donor_scan replaces prior long-donor guesses without duplicating",
              ld_calls == ["g1", "g1"] and len(run.guesses["g1"]) == 2,
              f"ld_calls={ld_calls} guesses={len(run.guesses['g1'])}")


def test_conditional_extra_starts_gate_on_start_zero_and_no_early_stop_overrides():
    print("\n#564: conditional extra starts gate on start 0 and --no-early-stop overrides")
    import json
    import tempfile

    from chemchi.core import pot_status as exstatus

    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        doc = as_candidates({
            "schema": 1,
            "partners": [{"label": "A", "elements": ["C", "O"], "bonds": [[0, 1]], "smiles": "C=O"}],
            "candidates": [{"rank": r, "changes": [], "products": []} for r in (1, 2, 3, 4)],
        })
        # 4 Candidates, each with 2 starts:
        #   c1: start 0 has guess under ceiling -> start 1 runs
        #   c2: start 0 has no peak -> start 1 skipped
        #   c3: start 0 is above ceiling -> start 1 skipped
        #   c4: start 0 failed -> start 1 runs as fallback
        grids = []
        for r in (1, 2, 3, 4):
            for s in (1, 2):
                name = f"c{r}_s{s}"
                grids.append({
                    "name": name, "folder": name, "answer": r, "start": f"s{s}",
                    "axes": [{"points": 5}], "atoms": [0, 1], "changes": [], "consequences": [],
                })
        plan = Plan(candidates=[], solvent="water", ceiling=150.0, starts=2, pool={},
                    poses=[], aligned=[], grids=grids, conformers=None, crest={})
        outcomes = {
            "c1_s1": {"guess": [0, 2], "above_ceiling": False, "failed": False},
            "c2_s1": {"guess": None, "above_ceiling": False, "failed": False},
            "c3_s1": {"guess": [0, 3], "above_ceiling": True, "failed": False},
            "c4_s1": {"guess": None, "above_ceiling": False, "failed": True},
        }

        def make_run(no_early_stop: bool, ceiling: float | None = 150.0) -> exroute._RouteRun:
            p = Plan(candidates=[], solvent="water", ceiling=ceiling, starts=2, pool={},
                     poses=[], aligned=[], grids=grids, conformers=None, crest={})
            run = exroute._RouteRun(exroute.RouteInputs(
                arm=exruntime.Arm(None, {}), tree=tree, env={}, document=doc,
                plan=p, binaries={}, cores=2, no_early_stop=no_early_stop))
            run.entries = list(grids)

            def fake_grid(entry):
                name = entry["folder"]
                out = outcomes.get(name, {"guess": None, "above_ceiling": False, "failed": False})
                folder = tree / "grids" / name
                folder.mkdir(parents=True, exist_ok=True)
                (folder / "grid.json").write_text(json.dumps({
                    "schema": 1, "name": name, "start": entry["start"],
                    "computed": 5, "not_computed": 0,
                    "e_stop": None, "rows": [],
                    "guess": out["guess"], "above_ceiling": out["above_ceiling"],
                    "guesses": [], "failed": out["failed"],
                    "failure": "xtb died" if out["failed"] else None,
                }))
                run.grid_data[name] = {
                    "computed": 5, "not_computed": 0, "e_stop": None,
                    "guesses": [], "guess": out["guess"], "path": [],
                    "above_ceiling": out["above_ceiling"], "failed": out["failed"],
                }

            run.run_grid = fake_grid  # type: ignore[method-assign]
            return run

        run = make_run(no_early_stop=False)
        ran = [e["folder"] for e in run._run_group_grids(run._driver_groups())]
        run._note_skipped_starts()
        check("default --ts runs start 1 for promising (c1) and failed (c4) and skips no-peak (c2) and above-ceiling (c3)",
              set(ran) == {"c1_s1", "c2_s1", "c3_s1", "c4_s1", "c1_s2", "c4_s2"}
              and run.skipped_extra_starts == 2 and run.total_extra_starts == 4,
              f"ran={ran} skipped={run.skipped_extra_starts}/{run.total_extra_starts}")
        check("conditional-starts note names --no-early-stop",
              any("conditional starts: skipped 2 of 4" in n and "--no-early-stop" in n
                  for n in run.notes),
              f"{run.notes}")

        # Status derives skipped extra starts from start 0's grid.json with no fake grid.json.
        check("skipped extra starts wrote no grid.json",
              not (tree / "grids" / "c2_s2" / "grid.json").exists()
              and not (tree / "grids" / "c3_s2" / "grid.json").exists())
        facts = {f["name"]: f for f in exstatus.grid_facts(tree, grids, 150.0)}
        check("grid_facts marks c2_s2 and c3_s2 as skipped and leaves others unskipped",
              facts["c2_s2"].get("skipped") is True
              and facts["c3_s2"].get("skipped") is True
              and "skipped" not in facts["c1_s2"]
              and "skipped" not in facts["c4_s2"],
              f"{facts}")
        above = exstatus.above_ceiling(tree, grids, 150.0)
        skipped = exstatus.skipped_extra_grids(tree, grids, 150.0)
        row_c2 = exstatus.route_status_row(
            tree, doc, plan, doc.candidates[1],
            saddles=[], answers={}, members={}, above=above, skipped=skipped)
        row_c3 = exstatus.route_status_row(
            tree, doc, plan, doc.candidates[2],
            saddles=[], answers={}, members={}, above=above, skipped=skipped)
        check("skipped Candidates read no peak / above the ceiling instead of grids waiting",
              row_c2["stage"] == "no peak" and row_c3["stage"] == "above the ceiling",
              f"c2={row_c2['stage']} c3={row_c3['stage']}")

        # Ceiling=None (--mapped) never skips extra starts.
        run_no_ceil = make_run(no_early_stop=False, ceiling=None)
        ran_nc = [e["folder"] for e in run_no_ceil._run_group_grids(run_no_ceil._driver_groups())]
        check("ceiling=None runs every start unconditionally",
              len(ran_nc) == 8, f"{ran_nc}")

        # Clean skipped grid.json written by ceiling=None test, then verify --no-early-stop runs them.
        for name in ("c2_s2", "c3_s2"):
            (tree / "grids" / name / "grid.json").unlink(missing_ok=True)
        run_all = make_run(no_early_stop=True)
        ran_all = [e["folder"] for e in run_all._run_group_grids(run_all._driver_groups())]
        check("--no-early-stop runs every planned start including previously skipped ones",
              set(ran_all) == {g["folder"] for g in grids}
              and (tree / "grids" / "c2_s2" / "grid.json").is_file()
              and (tree / "grids" / "c3_s2" / "grid.json").is_file(),
              f"{ran_all}")


def test_vfukui_descriptors_parse_cache_and_fallback():
    print("\ndescriptors: parse xtb --vfukui, cache by geometry hash, fallback to None")
    import stat
    import tempfile

    from chemchi.core import pot_descriptors as pdesc

    sample_stdout = (
        "         4        2.0000           -0.4356516             -11.8547 (HOMO)\n"
        "         5                          0.1215137               3.3066 (LUMO)\n"
        "Fukui index Calculation\n"
        "Fukui functions:\n"
        "     #        f(+)     f(-)     f(0)\n"
        "     1O       0.092    0.595    0.344\n"
        "     2H       0.454    0.202    0.328\n"
        "     3H       0.454    0.202    0.328\n"
    )
    charges_text = "-0.600\n0.300\n0.300\n"
    parsed = pdesc.parse_vfukui(sample_stdout, charges_text, {(0, 1): 0.92, (0, 2): 0.92}, 3)
    check("parse_vfukui extracts homo/lumo, fp/fm/f0, charges, and wbo",
          parsed is not None
          and parsed["homo_ev"] == -11.8547
          and parsed["lumo_ev"] == 3.3066
          and parsed["fp"] == [0.092, 0.454, 0.454]
          and parsed["fm"] == [0.595, 0.202, 0.202]
          and parsed["charges"] == [-0.6, 0.3, 0.3]
          and parsed["wbo"] == {(0, 1): 0.92, (0, 2): 0.92},
          f"{parsed}")
    check("parse_vfukui returns None on wrong atom count",
          pdesc.parse_vfukui(sample_stdout, charges_text, {}, 2) is None)

    atoms = [("O", 0.0, 0.0, 0.0), ("H", 0.757, 0.586, 0.0), ("H", -0.757, 0.586, 0.0)]
    no_xtb = pdesc.XtbEnv(binary=None, env={})
    check("vfukui_descriptors returns None gracefully when xtb is unavailable",
          pdesc.vfukui_descriptors(atoms, 0, 0, "water", no_xtb) is None)

    with tempfile.TemporaryDirectory() as tmp:
        counter = Path(tmp) / "calls.txt"
        fake_xtb = Path(tmp) / "fake_xtb.py"
        fake_xtb.write_text(
            f"#!{sys.executable}\n"
            "from pathlib import Path\n"
            f"c = Path({str(counter)!r})\n"
            "c.write_text((c.read_text() if c.exists() else '') + '1\\n')\n"
            "Path('charges').write_text('-0.6\\n0.3\\n0.3\\n')\n"
            "Path('wbo').write_text('1 2 0.92\\n1 3 0.92\\n')\n"
            f"print({sample_stdout!r})\n",
            encoding="utf-8",
        )
        fake_xtb.chmod(fake_xtb.stat().st_mode | stat.S_IXUSR)
        xtb_env = pdesc.XtbEnv(binary=fake_xtb, env={})
        first = pdesc.vfukui_descriptors(atoms, 0, 0, "water", xtb_env)
        second = pdesc.vfukui_descriptors(atoms, 0, 0, "water", xtb_env)
        calls = len(counter.read_text().splitlines()) if counter.exists() else 0
        check("vfukui_descriptors caches by geometry hash and runs xtb once",
              first is not None and first == second and calls == 1,
              f"calls={calls}, first={first}")

        failing_xtb = Path(tmp) / "fail_xtb.py"
        failing_xtb.write_text(f"#!{sys.executable}\nimport sys; sys.exit(1)\n",
                               encoding="utf-8")
        failing_xtb.chmod(failing_xtb.stat().st_mode | stat.S_IXUSR)
        check("vfukui_descriptors returns None gracefully when xtb fails",
              pdesc.vfukui_descriptors(atoms, 0, 0, None,
                                       pdesc.XtbEnv(binary=failing_xtb, env={})) is None)

        # partner_descriptors reads job.inp charge/mult and returns None if any partner fails.
        step_dir = Path(tmp) / "step"
        p_a = step_dir / "partners" / "A"
        p_a.mkdir(parents=True)
        (p_a / "job.xyz").write_text("3\n\nO 0 0 0\nH 0.76 0.59 0\nH -0.76 0.59 0\n")
        (p_a / "job.inp").write_text("! XTB Opt\n* xyzfile 1 2 job.xyz\n")
        args_log = Path(tmp) / "args.txt"
        recording_xtb = Path(tmp) / "rec_xtb.py"
        recording_xtb.write_text(
            f"#!{sys.executable}\n"
            "import sys\n"
            "from pathlib import Path\n"
            f"Path({str(args_log)!r}).write_text(' '.join(sys.argv[1:]))\n"
            "Path('charges').write_text('-0.6\\n0.3\\n0.3\\n')\n"
            "Path('wbo').write_text('1 2 0.92\\n1 3 0.92\\n')\n"
            f"print({sample_stdout!r})\n",
            encoding="utf-8",
        )
        recording_xtb.chmod(recording_xtb.stat().st_mode | stat.S_IXUSR)
        doc_p = as_candidates({
            "schema": 1,
            "partners": [{"label": "A", "job": "partners/A", "smiles": "",
                          "elements": ["O", "H", "H"], "bonds": [[0, 1], [0, 2]]}],
            "candidates": [],
        })
        p_descs = pdesc.partner_descriptors(
            step_dir, doc_p, "water", pdesc.XtbEnv(binary=recording_xtb, env={}))
        recorded = args_log.read_text() if args_log.exists() else ""
        check("partner_descriptors passes job.inp charge/uhf (--chrg 1 --uhf 1) to xtb",
              p_descs is not None and "A" in p_descs
              and "--chrg 1" in recorded and "--uhf 1" in recorded,
              f"recorded={recorded!r} descs={p_descs}")
        check("partner_descriptors returns None when xtb fails",
              pdesc.partner_descriptors(
                  step_dir, doc_p, "water",
                  pdesc.XtbEnv(binary=failing_xtb, env={})) is None)


def test_klopman_salem_scoring_and_role_matcher_fallback():
    print("\npriority: Klopman-Salem descriptors score forming pairs and fall back to _RoleMatcher")
    doc = as_candidates({
        "schema": 1,
        "partners": [
            {"label": "A", "elements": ["C", "O", "C"],
             "bonds": [[0, 1], [0, 2]], "smiles": "CC=O"},
            {"label": "B", "elements": ["O", "H", "C", "C"],
             "bonds": [[0, 1], [0, 2], [2, 3]], "smiles": "CCO"},
        ],
        "candidates": [
            # c1 and c2 have identical prep cost (1.0) and neutrality (neutral), differing only in forming pair
            {"rank": 1,
             "changes": [{"atoms": [["A", 0], ["B", 0]], "kind": "formed"},
                         {"atoms": [["A", 0], ["A", 2]], "kind": "broken"}],
             "products": [{"smiles": "CO", "charge": 0, "unpaired": 0}]},
            {"rank": 2,
             "changes": [{"atoms": [["A", 2], ["B", 3]], "kind": "formed"},
                         {"atoms": [["B", 2], ["B", 3]], "kind": "broken"}],
             "products": [{"smiles": "CC", "charge": 0, "unpaired": 0}]},
        ],
    })
    orders = {"A": {(0, 2): 1.0}, "B": {(2, 3): 1.0}}
    descriptors = {
        "A": {
            "charges": [0.45, -0.45, 0.10],
            "fp": [0.55, 0.35, 0.10],
            "fm": [0.10, 0.80, 0.10],
            "f0": [0.32, 0.58, 0.10],
        },
        "B": {
            "charges": [-0.55, 0.35, 0.10, 0.10],
            "fp": [0.10, 0.60, 0.15, 0.15],
            "fm": [0.65, 0.10, 0.15, 0.10],
            "f0": [0.38, 0.35, 0.15, 0.12],
        },
    }
    # With descriptors present and sites={}, Klopman-Salem alone separates c1 > c2.
    ks_scores = expriority.priority_scores(
        doc, [1, 2],
        expriority.PriorityContext(orders=orders, shared={}, sites={},
                                   descriptors=descriptors))
    check("Klopman-Salem ranks high-Fukui opposite-charge c1 above c2 with empty sites",
          ks_scores[1] > ks_scores[2], f"{ks_scores}")

    # With descriptors=None and sites={}, both tie (fallback to _RoleMatcher).
    fb_tie = expriority.priority_scores(
        doc, [1, 2],
        expriority.PriorityContext(orders=orders, shared={}, sites={},
                                   descriptors=None))
    check("without descriptors and without sites, c1 and c2 tie under _RoleMatcher fallback",
          abs(fb_tie[1] - fb_tie[2]) < 1e-9, f"{fb_tie}")


def suite_tmpdir_path() -> str:
    return os.environ.get("TMPDIR", "/tmp")


def test_partner_sites_and_bond_orders_respect_job_inp_charge_and_spin():
    print("\npriority/drivers: partner_sites and bond_orders use job.inp charge and spin")
    import tempfile
    from chemchi.build import structure
    from chemchi.core import pot_drivers as exdrivers

    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        partner_dir = tree / "partners" / "A"
        partner_dir.mkdir(parents=True)
        (partner_dir / "job.xyz").write_text(
            "2\nOH radical anion stand-in\nO 0.0 0.0 0.0\nH 0.96 0.0 0.0\n")
        (partner_dir / "job.inp").write_text(
            "! GFN2-xTB\n* xyzfile -1 2 job.xyz\n")
        doc = {
            "schema": 1,
            "partners": [{"label": "A", "job": "partners/A", "smiles": ""}],
            "candidates": [],
        }

        seen_charges: list[int] = []
        orig_reactivity = structure.reactivity

        def spy_reactivity(atoms, charge, smiles, bonds):
            seen_charges.append(charge)
            return orig_reactivity(atoms, charge, smiles, bonds)

        structure.reactivity = spy_reactivity  # type: ignore[assignment]
        try:
            expriority.partner_sites(tree, doc)
        finally:
            structure.reactivity = orig_reactivity  # type: ignore[assignment]
        check("partner_sites reads charge -1 from job.inp when smiles is absent",
              seen_charges == [-1], f"seen_charges={seen_charges}")

        seen_states: list[tuple] = []
        orig_sp = exdrivers._single_point

        def spy_sp(binary, atoms, state, solvent, env):
            seen_states.append(state)
            return {(0, 1): 1.0}

        exdrivers._single_point = spy_sp  # type: ignore[assignment]
        try:
            orders, notes = exdrivers.bond_orders(Path("xtb"), tree, doc, None, {})
        finally:
            exdrivers._single_point = orig_sp  # type: ignore[assignment]
        check("bond_orders reads (charge=-1, unpaired=1) from job.inp",
              seen_states == [(-1, 1)] and "A" in orders and not notes,
              f"seen_states={seen_states} notes={notes}")


def test_pruning_ordering_and_screening_rules():
    print("\npriority/drivers/route: aromatic/multi-CC pruning, simplicity ordering, and 600 kJ/mol screening")
    from chemchi.core import pot_drivers as exdrivers
    from chemchi.core import pot_priority as expriority
    from chemchi.core import pot_records as exrecords
    from chemchi.core import pot_runtime as exruntime
    from chemchi.core import pot_step_route as exroute

    # Benzene (6 C ring 0..5 + 1 H at 6 attached to C0) + methyl radical-like probe
    benzene_bonds = [[0, 1], [1, 2], [2, 3], [3, 4], [4, 5], [5, 0], [0, 6]]
    partner_a = {
        "label": "A", "smiles": "c1ccccc1",
        "elements": ["C", "C", "C", "C", "C", "C", "H"],
        "bonds": benzene_bonds,
    }
    arom = exdrivers.aromatic_ring_bonds(partner_a)
    check("aromatic_ring_bonds finds all 6 ring bonds and excludes C-H",
          len(arom) == 6 and (0, 1) in arom and (0, 6) not in arom,
          f"arom={arom}")

    doc = {
        "schema": 1, "solvent": "water", "partners": [partner_a],
        "candidates": [
            {"rank": 1, "changes": [{"kind": "broken", "atoms": [["A", 0], ["A", 1]]}],
             "products": [{"smiles": "C=CC=CC=C", "charge": 0, "unpaired": 0}]},
            {"rank": 2, "changes": [{"kind": "broken", "atoms": [["A", 0], ["A", 6]]}],
             "products": [{"smiles": "c1ccccc1", "charge": 0, "unpaired": 0}]},
        ],
    }
    kept, _shared = exdrivers.gridded(doc, {})
    check("gridded prunes enumerated aromatic-ring C-C cleavage and keeps C-H",
          [c["rank"] for c in kept] == [2], f"kept={[c['rank'] for c in kept]}")

    mapped_doc = {**doc, "source": {"kind": "mapped"}}
    kept_mapped, _ = exdrivers.gridded(mapped_doc, {})
    check("gridded preserves mapped aromatic-ring reaction",
          [c["rank"] for c in kept_mapped] == [1, 2],
          f"kept_mapped={[c['rank'] for c in kept_mapped]}")

    propane = {
        "label": "A", "smiles": "CCC",
        "elements": ["C", "C", "C"], "bonds": [[0, 1], [1, 2]],
    }
    cc_doc = {
        "schema": 1, "solvent": "water", "partners": [propane],
        "candidates": [
            {"rank": 1, "changes": [
                {"kind": "broken", "atoms": [["A", 0], ["A", 1]]},
                {"kind": "broken", "atoms": [["A", 1], ["A", 2]]},
            ], "products": [{"smiles": "C", "charge": 0, "unpaired": 0}]},
            {"rank": 2, "changes": [
                {"kind": "broken", "atoms": [["A", 0], ["A", 1]]},
            ], "products": [{"smiles": "CC", "charge": 0, "unpaired": 0}]},
        ],
    }
    kept_cc, _ = exdrivers.gridded(cc_doc, {})
    check("gridded prunes >=2 unstrained C-C sigma cleavages and keeps single C-C",
          [c["rank"] for c in kept_cc] == [2], f"kept_cc={[c['rank'] for c in kept_cc]}")

    # Ordering: aromatic C-C bond costs 1.65 (not 0.35), and (2, 1) beats (2, 3).
    check("aromatic C-C _bond_cost penalizes dearomatization above alkene pi",
          expriority._bond_cost(["C", "C"], (0, 1), 1.40, False, aromatic=True) > 1.5
          and expriority._bond_cost(["C", "C"], (0, 1), 1.80, False, aromatic=False) < 0.5)
    c_simple = {"changes": [
        {"kind": "formed", "atoms": [["A", 0], ["A", 2]]},
        {"kind": "formed", "atoms": [["A", 1], ["A", 3]]},
        {"kind": "broken", "atoms": [["A", 0], ["A", 1]]},
    ]}
    c_complex = {"changes": [
        *c_simple["changes"],
        {"kind": "broken", "atoms": [["A", 2], ["A", 3]]},
        {"kind": "broken", "atoms": [["A", 3], ["A", 4]]},
    ]}
    check("(2, 1) has lower complexity score than (2, 3)",
          expriority._candidate_complexity(c_simple)
          < expriority._candidate_complexity(c_complex))
    c_shuttle = {"changes": [
        {"kind": "formed", "atoms": [["A", 0], ["A", 1]]},
        {"kind": "broken", "atoms": [["A", 1], ["A", 2]]},
        {"kind": "formed", "atoms": [["A", 2], ["A", 3]]},
        {"kind": "broken", "atoms": [["A", 3], ["A", 4]]},
        {"kind": "broken", "atoms": [["A", 0], ["A", 4]]},
    ]}
    elems = {"A": ["C", "H", "O", "H", "C"]}
    check("transferred H in _candidate_complexity discounts shuttle steps",
          expriority._candidate_complexity(c_shuttle, elems) == 3.0)

    # Screening: _stageable rejects >600 kJ/mol unless --no-early-stop.
    plan = exrecords.Plan(
        candidates=[], solvent=None, ceiling=1000.0, starts=1,
        pool={}, poses=[], aligned=[], grids=[], conformers=None, crest={})
    run = exroute._RouteRun(exroute.RouteInputs(
        arm=exruntime.Arm(None, {}), tree=".", env={}, document=doc,
        plan=plan, binaries={}, cores=1, no_early_stop=False))
    high_guess = [{"barrier": 650.0, "above_ceiling": False}]
    ok_guess = [{"barrier": 450.0, "above_ceiling": False}]
    check("_stageable screens >600 kJ/mol guess and allows <=600 kJ/mol",
          not run._stageable("g1", high_guess) and run._stageable("g2", ok_guess))
    run_all = exroute._RouteRun(exroute.RouteInputs(
        arm=exruntime.Arm(None, {}), tree=".", env={}, document=doc,
        plan=plan, binaries={}, cores=1, no_early_stop=True))
    check("--no-early-stop bypasses 600 kJ/mol screening cap",
          run_all._stageable("g1", high_guess))


TESTS = [
    "test_priority_scores_rank_pi_neutral_role_match_above_cc_zwitterion",
    "test_steric_hinge_ignores_benign_ec_and_penalises_clashing_ec",
    "test_order_grids_groups_starts_of_each_driver_set_in_priority_order",
    "test_continuous_queue_early_stops_on_dry_streak_and_resets_on_new_basin",
    "test_long_donor_is_scoped_and_idempotent",
    "test_conditional_extra_starts_gate_on_start_zero_and_no_early_stop_overrides",
    "test_vfukui_descriptors_parse_cache_and_fallback",
    "test_klopman_salem_scoring_and_role_matcher_fallback",
    "test_partner_sites_and_bond_orders_respect_job_inp_charge_and_spin",
    "test_pruning_ordering_and_screening_rules",
]
SLOW_TESTS: list[str] = []
BLACK_BOX_TESTS: list[str] = []


if __name__ == "__main__":
    if os.environ.get("CHEMCHI_TEST_WORKER_CHANNEL"):
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    else:
        with suite_tmpdir():
            code = run_script(TESTS, sys.argv[1:], globals(), FAILURES,
                              SLOW_TESTS)
    raise SystemExit(code)
