"""The Consent block's published defaults: the bound flags and their help.

The screen's own consent rows are gone with the screen tier: a plan records
the solvent, the ceiling, the conformer search and the bounds it was given, and
`tests/test_explore_plan.py` and `tests/test_explore_crest_consent.py` pin
those records.
"""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from support.runner import (
    FAILURES,
    check,
    run_script,
)
from support.fixtures import run_chemchi


def test_the_bound_flags_state_their_published_defaults():
    print("\n#410: the bound flags default to None, and their help still "
          "states the published 2, 3 and 5")
    code, out, err = run_chemchi(["pot", "propose", "--help"])
    flat = " ".join(out.split())
    check("propose --help exits 0", code == 0, f"{code} {err[-200:]}")
    for flag, default in (("--max-form N", "2"), ("--max-break N", "3"),
                          ("--max-changes N", "5")):
        at = flat.find(f"{flag} with --enumerate:")
        end = flat.find(")", at)
        line = flat[at:end + 1] if at >= 0 else ""
        check(f"{flag} states its default {default} and never None",
              at >= 0 and line.endswith(f"(default: {default})")
              and "None" not in line,
              line or flat[:300])


SLOW_TESTS = []

BLACK_BOX_TESTS = [
    "test_the_bound_flags_state_their_published_defaults",
]

TESTS = [
    "test_the_bound_flags_state_their_published_defaults",
]


if __name__ == "__main__":
    if os.environ.get("CHEMCHI_TEST_WORKER_CHANNEL"):
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    else:
        code = run_script(TESTS, sys.argv[1:], globals(), FAILURES, SLOW_TESTS)
    raise SystemExit(code)
