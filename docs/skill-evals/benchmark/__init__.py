"""The benchmark: orcamon's reaction workflow played on TS-tools' reaction set.

`listing.py`, `scorer.py`, `arm.py` and `record.py` are standard library only
and are imported by `../run.py`; `convert.py` needs RDKit and is run by hand,
once, to write `reactions.json`. Nothing here is imported by the package or
by the two test suites: a test starts `run.py` as a subprocess.
"""
