"""Two-pass coarse-to-fine 2D coordinate grids (`core/pot_grid.py` and
`core/pot_step_route.py`, ADR 0076).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import FAILURES, check, run_script


def test_coarse_grid_arithmetic_and_short_axis_bypass():
    print("\ncoarse grid: should_use_coarse, coarse_indices, refinement_rows")
    from chemchi.core import pot_grid as eg

    # 1D and small 2D grids (<= 7 points on either axis) bypass coarse-to-fine.
    check("1D grid does not use coarse",
          not eg.should_use_coarse([{"points": 12}]), "")
    check("2D grid with a short axis (<= 7 points) does not use coarse",
          not eg.should_use_coarse([{"points": 12}, {"points": 7}]), "")
    check("2D grid with both axes > 7 points uses coarse",
          eg.should_use_coarse([{"points": 9}, {"points": 8}]), "")

    # coarse_indices always includes 0 and points - 1, stepping by 2.
    check("coarse_indices(9) == [0, 2, 4, 6, 8]",
          eg.coarse_indices(9) == [0, 2, 4, 6, 8], f"{eg.coarse_indices(9)}")
    check("coarse_indices(10) == [0, 2, 4, 6, 8, 9]",
          eg.coarse_indices(10) == [0, 2, 4, 6, 8, 9], f"{eg.coarse_indices(10)}")
    check("coarse_indices(6) == [0, 2, 4, 5]",
          eg.coarse_indices(6) == [0, 2, 4, 5], f"{eg.coarse_indices(6)}")

    # refinement_rows takes ±1 coarse cell around each viable peak.
    c_rows = eg.coarse_indices(11)  # [0, 2, 4, 6, 8, 10]
    ref = eg.refinement_rows(c_rows, [2], 11)  # peak at coarse idx 2 -> fine row 4 -> band 2..6
    check("refinement_rows around coarse index 2 (fine row 4) covers rows 2..6",
          ref == [2, 3, 4, 5, 6], f"{ref}")
    ref_edge = eg.refinement_rows(c_rows, [0], 11)
    check("refinement_rows at boundary coarse index 0 covers rows 0..2",
          ref_edge == [0, 1, 2], f"{ref_edge}")


def test_refined_guesses_maps_band_peak_to_full_grid_coordinates():
    print("\ncoarse grid: refined_guesses finds minimax crossing across a mid-grid band")
    from chemchi.core import pot_grid as eg

    # Fine band for outer rows [4, 5, 6, 7, 8] of a 15-row grid, 5 inner columns.
    # A ridge runs along sub-row 2 (fine row 6) with its lowest saddle at col 3 (energy 2.0).
    sub_matrix = [
        [0.0, 0.0, 0.0, 0.0, 0.0],
        [0.5, 0.5, 0.5, 0.5, 0.5],
        [5.0, 5.0, 5.0, 2.0, 5.0],
        [0.4, 0.4, 0.4, 0.4, 0.4],
        [0.1, 0.1, 0.1, 0.1, 0.1],
    ]
    found = eg.refined_guesses(sub_matrix, set(), ([4, 5, 6, 7, 8], 15))
    check("finds the exact saddle at full-grid (6, 3) with energy 2.0",
          len(found) >= 1 and found[0]["point"] == (6, 3)
          and found[0]["energy"] == 2.0 and found[0]["above_ceiling"] is False,
          f"{found}")

    # Above-ceiling cutoff flags the guess and stops.
    flagged = eg.refined_guesses(
        sub_matrix, set(), ([4, 5, 6, 7, 8], 15),
        above=lambda e: e > 1.5)
    check("above-ceiling cutoff flags the refined guess",
          len(flagged) == 1 and flagged[0]["above_ceiling"] is True,
          f"{flagged}")


def test_refinement_rows_skips_gap_and_coarse_fallback_maps_to_fine():
    print("\ncoarse grid: refinement_rows skips unrequested gap rows and fallback maps indices")
    from chemchi.core import pot_grid as eg
    from chemchi.core import pot_step_route as exroute

    c_rows = eg.coarse_indices(11)  # [0, 2, 4, 6, 8, 10]
    rows = eg.refinement_rows(c_rows, [0, 4], 11)
    check("refinement_rows omits gap rows 3..5 between disjoint peaks",
          rows == [0, 1, 2, 6, 7, 8, 9, 10], f"got {rows}")

    c_cols = eg.coarse_indices(9)  # [0, 2, 4, 6, 8]
    mapped = exroute._on_fine_grid(
        [{"point": (2, 3), "path": [(0, 0), (1, 2), (2, 3)], "energy": -1.0}],
        c_rows, c_cols)
    check("_on_fine_grid maps coarse point and path to fine indices",
          mapped[0]["point"] == (4, 6)
          and mapped[0]["path"] == [(0, 0), (2, 4), (4, 6)],
          f"got {mapped}")


BLACK_BOX_TESTS = []

SLOW_TESTS = []

TESTS = [
    "test_coarse_grid_arithmetic_and_short_axis_bypass",
    "test_refined_guesses_maps_band_peak_to_full_grid_coordinates",
    "test_refinement_rows_skips_gap_and_coarse_fallback_maps_to_fine",
]


if __name__ == "__main__":
    raise SystemExit(run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS))
