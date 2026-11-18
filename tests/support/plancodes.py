"""The plan-code grammar's rows and prefix sets, which both gates' tests check.

Two gates refuse a plan-code citation: `tools/issue_references.py` (comments
and docstrings under `src/chemchi`) and the public-tier scan in
`tests/test_docs.py`. Each test file plants every row below and checks what
its gate flags. A row marks the gap between a prefix and its digits with `|`,
which `plant` removes, so no file holds a literal citation the checkout scan
would flag.
"""

# (row, flagged): the input and whether the grammar flags it. A row that holds
# a newline is a group wrapped over two lines.
_ROWS = [
    ("(D|4)", True),
    ("(D|4, D|7)", True),
    ("(D|2-D|6)", True),
    ("(D|2\u2013D|6)", True),
    ("(XC|9)", True),
    ("(RV|3)", True),
    ("(D|4, sort)", True),
    ("(D|6: several at once)", True),
    ("(D|15, #75)", True),
    ("(#202, D|5, D|9)", True),
    ("(P1, D|7)", True),
    ("(D|8, \u00a7 Facts)", True),
    ("(see `cuts()`, D|8)", True),
    ("( D|8)", True),
    ("(after D|7's merging)", True),
    ("# D|5: a new job opens", True),
    ('print("\\nD|7: v cycles")', True),
    ('"\\nD|3/D|4: the pick"', True),
    ("# PF|6/D|8: the pick", True),
    ("D|8's reasons", True),
    ("RV|3\u2019s rule", True),
    ("\u00a7D|12, the existing ones", True),
    ("\u00a7 D|12", True),
    ("(D|4,\n D|7)", True),
    ("! B3LYP D3BJ def2-SVP", False),
    ("DFT-D3", False),
    ("(the D|4 dispersion correction)", False),
    ("[PX3;!$(P=*)]", False),
    ("HybridizationType.SP3", False),
    ("#FF8000", False),
    ('"D|1", "--set"', False),
    ('"D|1  another reaction" in out', False),
    ("(CO|2 and H2O)", False),
    ("CF|3 group", False),
    ("(PAL4)", False),
    ("C12-O3", False),
    ("\u00a73a of the licence", False),
    ("the geometry D|5 says", False),
    ("GFN2, B3LYP, MMFF94", False),
    ("DFT-D3's correction", False),
    ("(D3BJ)", False),
    ("(x.D4)", False),
    ("(a/D4)", False),
    ("(_D4)", False),
    ("(D4x)", False),
    ("(D123)", False),
]

# The prefixes the gates hold, and the formula stems they leave out.
GATED_PREFIXES = [
    "D", "RV", "XC", "WF", "PX", "UX", "AG", "GS", "AF", "BD", "RF", "DE",
    "UP", "PF", "ST", "FF", "BL", "LY", "RX", "DC", "FX", "RR", "MO", "PA",
    "DL", "FS", "NM", "HP", "DF", "UW", "CA", "MF", "LL", "RW", "SG", "PP",
]
EXCLUDED_STEMS = ["CO", "CS", "CF", "BF", "PB", "AR", "SP"]
# Letters that are no plan prefix.
UNKNOWN_PREFIXES = ["QQ", "XY", "E", "Z"]


def plant(row):
    """The row as the grammar reads it: the `|` gaps removed."""
    return row.replace("|", "")


def rows(flagged):
    """The planted rows the grammar flags (`flagged` True) or leaves alone."""
    return [plant(text) for text, want in _ROWS if want is flagged]


def prefix_form(prefix):
    """The planted citation `(<prefix>1)`."""
    return f"({prefix}1)"
