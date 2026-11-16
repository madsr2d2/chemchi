# The README's --help blocks are pasted from the floor Python

The README pastes each command's `--help` at `COLUMNS=90`, and
`test_the_readme_help_matches_the_parser` holds every block equal to the
parser's output byte for byte. CI runs the suite on the supported floor
(Python 3.11) and the newest stable Python (3.15). From 3.13, argparse renders
the same parser differently: an option with a short and a long form reads
`-o, --output FILE` where 3.11 and 3.12 read `-o FILE, --output FILE`, and a
long usage line wraps its groups at other points. Measured on 2026-11-16:
8 of the pasted blocks differ under 3.15.2 and none under 3.11.18.

One README cannot equal both renderings, so the blocks are pasted from 3.11 or
3.12, where the byte comparison runs. Under 3.13 and newer, the test instead
checks that every block names every option string the parser has. That check
holds under every version, so an option added without re-pasting still fails
on the newest Python.
