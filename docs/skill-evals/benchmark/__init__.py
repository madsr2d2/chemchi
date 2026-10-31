"""The benchmark: orcamon's reaction workflow played on TS-tools' reaction set.

`listing.py`, `scorer.py`, `arm.py` and `record.py` are standard library only
and are imported by `../run.py`; `convert.py` needs RDKit and is run by hand,
once, to write `reactions.json`. Nothing here is imported by the package or
by the two test suites: a test starts `run.py` as a subprocess.

The chain the arm plays lives in the package (`orcamon.core.chain`), so this
checkout's `src` goes on the interpreter's path before any benchmark module
imports it: the benchmark then measures the code it ships with, not whichever
orcamon is installed.
"""
import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parents[3] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

