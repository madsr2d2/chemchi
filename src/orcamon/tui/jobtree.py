"""The job list's rows, as a pure function (D7).

The trie and the row layout live here, free of Textual and numpy, so
`test_monitor.py` checks every layout rule in a millisecond and the widget
(UX8) only has to fill its `DataTable`. A row is a folder, a job, or a job
that also folds its children: `build_rows` turns labels and the set of open
folders into them, `folders` lists what can be folded, and `ancestors` says
which folds a job needs to be shown.
"""
from __future__ import annotations

from dataclasses import dataclass, field

# D5: a job's status in the list, short enough for its 7-cell column; ` !`
# marks one carrying attention flags. The styles stay `_status_style`'s.
STATUS_SHORT = {
    "running": "run",
    "stalled?": "run?",
    "quiet": "quiet",
    "queued": "queue",
    "finished": "fin",
    "failed": "fail",
    "stopped": "stop",
    "not run": "—",
}


def status_short(status_value: str, flagged: bool) -> str:
    """The list's status cell for a job (D5)."""
    return STATUS_SHORT[status_value] + (" !" if flagged else "")


@dataclass(frozen=True)
class Row:
    """One line of the job list (D7).

    `job` is the job's label for a job row, `folder` the folder path a row
    folds; `is_open` is only meaningful together with `folder`.
    """
    key: str
    text: str
    depth: int
    job: str | None
    folder: str | None
    is_open: bool


@dataclass
class _Node:
    """A node of the label trie. `name` is its own (possibly merged) part,
    `path` the full path its row is keyed by."""
    name: str
    path: str
    is_job: bool = False
    children: dict[str, "_Node"] = field(default_factory=dict)


def _tree(labels: list[str]) -> _Node:
    """The trie of `labels`, with D7's merging applied below the root (the
    root is not a path, so it never takes part in a merge)."""
    root = _Node("", "")
    for label in labels:
        parts = label.split("/")
        node = root
        for i, part in enumerate(parts):
            node = node.children.setdefault(part, _Node(part, "/".join(parts[:i + 1])))
        node.is_job = True
    for child in root.children.values():
        _merge(child)
    return root


def _merge(node: _Node) -> None:
    """Merge `node` with its only child while both are pure folders (D7).

    A job never merges, and a runner-up that is a job is not a folder either.
    The merged node keeps its place and depth, so its `name` and `path`
    become `b/c`.
    """
    for child in list(node.children.values()):
        _merge(child)
    while (not node.is_job and len(node.children) == 1
           and not next(iter(node.children.values())).is_job):
        child = next(iter(node.children.values()))
        node.name = f"{node.name}/{child.name}"
        node.path = child.path
        node.children = child.children


def folders(labels: list[str]) -> list[str]:
    """Every folder path of the tree after D7's merging, in tree order. A job
    that folds its children is a folder path too."""
    order: list[str] = []

    def walk(node: _Node) -> None:
        for child in node.children.values():
            if child.children:  # a job leaf is never a prefix of a label
                order.append(child.path)
            walk(child)

    walk(_tree(labels))
    return order


def _cut(text: str, width: int) -> str:
    """D7: a text too long for the column is cut and ends in `…`."""
    return text[: width - 1] + "…" if len(text) > width else text


def build_rows(labels: list[str], open_folders: set[str], width: int = 40) -> list[Row]:
    """The tree's rows depth-first; children appear only below an open node
    (D7). A job that folds carries the marker and no slash, a folder the
    marker and a slash, a plain job two spaces where the marker would be."""
    rows: list[Row] = []

    def emit(node: _Node, depth: int) -> None:
        if not node.children:
            rows.append(Row(node.path, _cut("  " * depth + "  " + node.name, width),
                            depth, node.path, None, False))
            return
        is_open = node.path in open_folders
        marker = "▾ " if is_open else "▸ "
        if node.is_job:
            rows.append(Row(node.path, _cut("  " * depth + marker + node.name, width),
                            depth, node.path, node.path, is_open))
        else:
            rows.append(Row("dir:" + node.path,
                            _cut("  " * depth + marker + node.name + "/", width),
                            depth, None, node.path, is_open))
        if is_open:
            for child in node.children.values():
                emit(child, depth + 1)

    for child in _tree(labels).children.values():
        emit(child, 0)
    return rows


def ancestors(label: str, labels: list[str]) -> list[str]:
    """The folder paths (after D7's merging) that must be open for `label`'s
    row to show, outermost first."""
    found: list[str] = []

    def walk(node: _Node) -> None:
        for child in node.children.values():
            if child.children and label.startswith(child.path + "/"):
                found.append(child.path)
                walk(child)

    walk(_tree(labels))
    return found
