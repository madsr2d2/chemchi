"""Two hydrogens 0.9 Å apart are bonded: each surface that reads
`geometry.bonds` shows it. The rule itself is `test_the_covalent_bond_rule`."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import FAILURES, check, run_script, suite_tmpdir
from support.fixtures import DONE, _CYCLE, run_json, run_chemchi

# A C-H bond at 1.09 Å, two hydrogens 0.9 Å apart 3 Å from it, and a lone
# hydrogen: 10 electrons, so multiplicity 1 holds for the whole system.
HH = [("C", 0.0, 0.0, 0.0), ("H", 1.09, 0.0, 0.0),
      ("H", 4.0, 0.0, 0.0), ("H", 4.9, 0.0, 0.0), ("H", 9.0, 0.0, 0.0)]


def _xyz(atoms):
    return "".join(f"{el} {x} {y} {z}\n" for el, x, y, z in atoms)


def _argv(root):
    return ["--root", str(root), "--liveness", "mtime", "--no-cache"]


def test_select_walks_across_an_h_h_pair():
    print("\nselect: a walk crosses two hydrogens 0.9 Å apart")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "hh").mkdir()
        (root / "hh" / "job.inp").write_text("! B97-3c\n* xyz 0 1\n" + _xyz(HH) + "*\n")
        code, doc, err = run_json([*_argv(root), "select", "hh", "--atoms", "2",
                                   "--molecule"])
        check("the molecule of one hydrogen holds its H-H partner and nothing else",
              code == 0 and doc is not None and doc["atoms"] == [2, 3] and doc["count"] == 2,
              f"{code} {doc} {err!r}")


def test_check_sees_an_h_h_cut_at_the_qm_boundary():
    print("\ncheck: an H-H pair cut by the QM boundary costs a link atom's electron")
    import tempfile
    from pathlib import Path

    text = ("! QM/XTB B97-3c\n%qmmm\n  QMAtoms {2} end\n  Charge_Total 0\n"
            f"  Mult_Total 1\nend\n* xyz 0 1\n{_xyz(HH)}*\n")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "hh").mkdir()
        (root / "hh" / "job.inp").write_text(text)
        # The QM region is the one hydrogen 2: 1 electron, plus one hydrogen
        # cap for the cut H-H bond, is 2 electrons, which fit multiplicity 1.
        # Without the H-H bond it would be 1 electron and a parity warning.
        code, doc, err = run_json([*_argv(root), "check", "hh"])
        warnings = [] if doc is None else doc["warnings"]
        check("the cut H-H bond is counted, so the region's 2 electrons fit multiplicity 1",
              code == 0 and not any(w["code"] == "qm_parity" for w in warnings),
              f"{code} {warnings} {err!r}")
        check("and the bond to hydrogen is named as it was",
              any(w["code"] == "qm_boundary_h" for w in warnings), f"{warnings}")


def test_connectivity_reads_an_h_h_pair_as_a_bond_against_the_bond_orders():
    print("\nconnectivity: a printed bond-order block is read against the H-H bond")
    import tempfile
    from pathlib import Path

    block = ("CARTESIAN COORDINATES (ANGSTROEM)\n---------------------------------\n"
             + "".join(f"  {el}      {x:.6f}    {y:.6f}    {z:.6f}\n"
                       for el, x, y, z in HH))
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "bo").mkdir()
        (root / "bo" / "job.inp").write_text("! B97-3c Opt\n* xyz 0 1\n" + _xyz(HH) + "*\n")
        # The block prints the C-H bond and omits the H-H pair, whose order is
        # then 0.0: a distance-rule bond with no order is weak.
        (root / "bo" / "job.out").write_text(
            "\n".join([_CYCLE.format(n=1), block,
                       "FINAL SINGLE POINT ENERGY     -80.000000000"]) + "\n"
            + "  Mayer bond orders larger than 0.100000\n"
            + "B(  0-C ,  1-H ) :   0.9500 \n\n" + DONE + "\n")
        code, doc, err = run_json([*_argv(root), "connectivity", "bo"])
        orders = doc.get("bond_orders") if doc else None
        check("the H-H pair the distance rule bonds, with no printed order, is weak",
              code == 0 and orders is not None and orders["partial"] == []
              and orders["weak"] == [{"atoms": [2, 3], "elements": ["H", "H"],
                                      "distance": 0.9, "order": 0.0}],
              f"{code} {doc} {err!r}")


def test_describe_agrees_a_smiles_with_an_h_h_bond():
    print("\ndescribe: the SMILES of H2 agrees with a geometry whose H-H is 0.9 Å")
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "h2").mkdir()
        (root / "h2" / "job.inp").write_text(
            "# chemchi new: smiles [H][H] · canonical [H][H]\n"
            "! B97-3c\n* xyz 0 1\nH 0 0 0\nH 0.9 0 0\n*\n")
        code, doc, err = run_json([*_argv(root), "describe", "h2"])
        check("the SMILES's one bond is the geometry's, so the bonds come from the SMILES",
              code == 0 and doc is not None
              and doc["perception"]["bond_orders"] == "from SMILES"
              and doc["warnings"] == [],
              f"{code} {doc} {err!r}")


def test_an_irc_end_reads_an_h_h_pair_as_bonded():
    print("\nexplore: an IRC end's species holds two hydrogens 0.9 Å apart as one molecule")
    import tempfile
    from pathlib import Path

    from chemchi.core import pot_species as exspecies

    # The reactant end holds H2 at 0.9 Å beside a lone C-H; the product end
    # has pulled the pair to 1.4 Å. The step breaks one H-H bond.
    def end(path, distance):
        atoms = [("C", 0.0, 0.0, 0.0), ("H", 1.09, 0.0, 0.0),
                 ("H", 4.0, 0.0, 0.0), ("H", 4.0 + distance, 0.0, 0.0)]
        path.write_text(f"4\n\n{_xyz(atoms)}")

    with tempfile.TemporaryDirectory() as tmp:
        tree = Path(tmp)
        end(tree / "rc.xyz", 0.9)
        end(tree / "pc.xyz", 1.4)
        reaction, rc, pc = exspecies.record_reaction(
            tree, {"scan": "s", "ends": {"rc": "rc", "pc": "pc"}})
        check("the reactant end's bonds hold the H-H pair, the product end's do not",
              rc is not None and pc is not None
              and rc["bonds"] == [(0, 1), (2, 3)] and pc["bonds"] == [(0, 1)],
              f"{rc} {pc}")
        check("the reactant end is two molecules, the product end three",
              len(rc["species"].molecules) == 2 and len(pc["species"].molecules) == 3,
              f"{rc['species'].molecules} {pc['species'].molecules}")
        check("the step breaks one H-H bond",
              reaction is not None and reaction["changes"]["broken"] == [("H", "H")]
              and reaction["changes"]["formed"] == [], f"{reaction}")


def test_the_pane_and_snapshot_draw_an_h_h_bond():
    print("\nthe geometry text and `snapshot` draw two hydrogens 0.9 Å apart bonded")
    import tempfile
    from pathlib import Path

    from chemchi.shared import geometry_text

    pair = [("H", 0.0, 0.0, 0.0), ("H", 0.9, 0.0, 0.0)]
    bonded = geometry_text.render(pair, 40, 10, bond_list=[(0, 1)]).plain
    apart = geometry_text.render(pair, 40, 10, bond_list=[]).plain
    check("a bond between the two draws something a pair of atoms alone does not",
          bonded != apart)
    check("the renderer, left to find the bonds itself, draws the bonded pair",
          geometry_text.render(pair, 40, 10).plain == bonded)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "h2").mkdir()
        (root / "h2" / "job.inp").write_text("! B97-3c\n* xyz 0 1\nH 0 0 0\nH 0.9 0 0\n*\n")
        code, out, err = run_chemchi([*_argv(root), "snapshot", "h2", "--size", "40x10"])
        check("`snapshot` draws the bonded pair",
              code == 0 and out == bonded + "\n", f"{code} {out!r} {err!r}")


def test_the_conformer_pool_drops_a_member_whose_h_h_bond_formed():
    print("\nexplore: a conformer whose optimisation formed an H-H bond changed its graph")
    import tempfile
    from pathlib import Path

    from chemchi.core import pot_pools as expools

    with tempfile.TemporaryDirectory() as tmp:
        conf = Path(tmp) / "conf"
        for number, (start, final) in enumerate(((1.2, 1.2), (1.2, 0.9), (0.9, 1.2), (0.9, 0.95)), 1):
            member = conf / str(number)
            member.mkdir(parents=True)
            (member / "job.xyz").write_text(
                f"2\n\nH 0.0 0.0 0.0\nH {start} 0.0 0.0\n")
            (member / "job.out").write_text("")
            (member / "xtbopt.xyz").write_text(
                f"2\nenergy: -1.0 gnorm: 0.0\nH 0.0 0.0 0.0\nH {final} 0.0 0.0\n")
        kept = [number for number, _atoms, _energy in expools.etkdg_members(conf)]
        check("the members that kept their bond graph stay: no H-H bond before or after, "
              "or one before and after; the ones that formed or broke an H-H bond go",
              kept == [1, 4], f"{kept}")


BLACK_BOX_TESTS = [
    "test_select_walks_across_an_h_h_pair",
    "test_check_sees_an_h_h_cut_at_the_qm_boundary",
    "test_connectivity_reads_an_h_h_pair_as_a_bond_against_the_bond_orders",
    "test_describe_agrees_a_smiles_with_an_h_h_bond",
]

SLOW_TESTS = []

TESTS = [
    "test_select_walks_across_an_h_h_pair",
    "test_check_sees_an_h_h_cut_at_the_qm_boundary",
    "test_connectivity_reads_an_h_h_pair_as_a_bond_against_the_bond_orders",
    "test_describe_agrees_a_smiles_with_an_h_h_bond",
    "test_an_irc_end_reads_an_h_h_pair_as_bonded",
    "test_the_pane_and_snapshot_draw_an_h_h_bond",
    "test_the_conformer_pool_drops_a_member_whose_h_h_bond_formed",
]


if __name__ == "__main__":
    # A worker keeps the suite's shared temporary folder it was handed:
    # a second private one here would hide every fixture another worker
    # built.
    if os.environ.get("CHEMCHI_TEST_WORKER_CHANNEL"):
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    else:
        with suite_tmpdir():
            code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    raise SystemExit(code)
