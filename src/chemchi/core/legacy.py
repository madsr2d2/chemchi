"""The name that job folders written before the rename carry.

Provenance headers (`# <name> draft:`, `new:`, `replace:`, `dock:`,
`crest job:`) and a CREST job's `crest flags:` line sit in long-lived job
folders. A reader accepts the old name beside the current one; a writer only
ever writes the current one, and a writer that copies an ancestor's header
lines rewrites the old name. Nothing else falls back to the old name.
"""
from __future__ import annotations

import re

# Job folders written before the rename carry this name in their provenance
# headers and CREST flags line.
LEGACY_NAME = "orcamon"

# The regex alternation a reader matches a header's name with.
ANY_NAME = rf"(?:chemchi|{LEGACY_NAME})"

_LEADING_LEGACY = re.compile(rf"^(\s*#\s*){LEGACY_NAME}\b", re.IGNORECASE)


def spellings(prefix: str) -> tuple[str, str]:
    """`prefix`, a header prefix written with the current name, and the same
    prefix in the old name."""
    return prefix, prefix.replace("chemchi", LEGACY_NAME, 1)


def modernise(line: str) -> str:
    """`line` with a leading `# <old name>` rewritten to the current name."""
    return _LEADING_LEGACY.sub(r"\1chemchi", line)
