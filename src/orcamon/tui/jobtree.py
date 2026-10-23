"""The job list's rows, as a pure function (D8).

The trie and the row layout live here, free of Textual and numpy, so
`test_monitor.py` checks every layout rule in a millisecond and the widget
(UX8) only has to fill its `DataTable`. A row is a folder or a job's file:
`build_rows` turns `(label, tree_path)` entries and the set of open folders
into them, `folders` lists what can be folded, and `ancestors` says which
folds a job needs to be shown. A job is the file it is read from, under its
directory's folder. A folder row shows only its most severe kind and its
count: `folder_rollup` decides both, unthemed, and `folder_rollups` gives it
for every folder of a tree, the ones a fold hides included. A search flattens
the tree:
`matches` is the label-or-file predicate, `match_rank` puts the query's
contiguous matches above its subsequence-only ones, and `build_flat_rows` the
matching rows, with `build_view` choosing between the flat list and the tree.
A sort also flattens it: `status_rank` orders the statuses, `sort_entries`
orders the matching jobs, and `build_view` carries the `(column, reverse)`
choice. `row_path` names the filesystem path one row stands for, for a
Delete.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

# D5: a job's status in the list, short enough for its 7-cell column; ` !`
# marks one carrying attention flags. The text is unthemed: the status value
# crosses beside it for the application to style.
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


# The order the `status` header sorts by (sort): running at the very top, then
# the statuses that need a look, then the rest. Equal ranks fall back to the
# label, so the order is stable.
STATUS_ORDER = ("running", "stalled?", "quiet", "failed", "stopped", "queued",
                "finished", "not run")
_STATUS_RANK = {name: 2 * i for i, name in enumerate(STATUS_ORDER)}


def status_rank(status_value: str, flagged: bool = False) -> int:
    """A job's place under the `status` sort (sort): running first, then what
    needs a look, then the rest; a finished job carrying a flag sits just
    above a clean one. The doubled scale leaves that gap."""
    rank = _STATUS_RANK[status_value]
    return rank - 1 if flagged and status_value == "finished" else rank


@dataclass(frozen=True)
class Row:
    """One line of the job list (D8).

    `job` is the job's label for a file row, `folder` the folder path a row
    folds; `is_open` is only meaningful together with `folder`. `holds_file`
    says a folder directly holds a file row, so its own status cell stays
    empty while it is open (D10).
    """
    key: str
    text: str
    depth: int
    job: str | None
    folder: str | None
    is_open: bool
    holds_file: bool = False


FOLDER_KEY_PREFIX = "dir:"


def folder_key(path: str) -> str:
    """The row key of the folder at `path`: the one place the prefix is built,
    so the list and the application agree with the pure tree's rows."""
    return FOLDER_KEY_PREFIX + path


def is_folder_key(key: str) -> bool:
    """Whether a row key names a folder row rather than a job row."""
    return key.startswith(FOLDER_KEY_PREFIX)


def folder_path(key: str) -> str:
    """The folder path a folder row's key names."""
    return key[len(FOLDER_KEY_PREFIX):]


# D5, D9: the kinds a folder row can show, most severe first. `flagged` is not
# a Status: it is a job carrying an Attention flag that no kind above counts,
# i.e. a finished one (or a never-started one).
FOLDER_KINDS = ("failed", "running", "queued", "flagged")

# D5, D9: the plain word a folder row's cell shows beside its count, one per
# kind. The application maps the kind to a style; the text stays unthemed.
FOLDER_SHORT = {
    "failed": "fail",
    "running": "run",
    "queued": "queue",
    "flagged": "flag",
}


def folder_text(rollup: tuple[str, int] | None) -> str:
    """A folder row's plain status text (D5, D9): its count and the word for
    its most severe kind, or the empty cell when it shows nothing (D10)."""
    if rollup is None:
        return ""
    kind, count = rollup
    return f"{count} {FOLDER_SHORT[kind]}"

# The statuses the kinds above `flagged` already count, as `Status` values: a
# flag on one of them is never counted a second time.
_FOLDER_COUNTED = frozenset(("failed", "stopped", "running", "stalled?",
                             "quiet", "queued"))


def folder_rollup(row: Row, statuses: list[tuple[str, bool]]) -> tuple[str, int] | None:
    """A folder row's status (D5, D9): the most severe kind among the jobs
    below it and that kind's count, in `FOLDER_KINDS` order, or None when
    nothing needs a look, or while the row is open directly over a file row
    that carries the status (D10). `statuses` are each job's status value and
    whether it carries an Attention flag, as `status_short` takes them; the
    caller themes the kind and words it with `folder_text`."""
    return _folder_rollup(row.is_open, row.holds_file, statuses)


def _folder_rollup(is_open: bool, holds_file: bool,
                   statuses: list[tuple[str, bool]]) -> tuple[str, int] | None:
    """`folder_rollup` from the two row flags, so `folder_rollups` can roll a
    folder it has not built a filler `Row` for."""
    if is_open and holds_file:
        return None
    failed = sum(status in ("failed", "stopped") for status, _ in statuses)
    running = sum(status in ("running", "stalled?", "quiet")
                  for status, _ in statuses)
    queued = sum(status == "queued" for status, _ in statuses)
    flagged = sum(flag and status not in _FOLDER_COUNTED
                  for status, flag in statuses)
    for kind, count in zip(FOLDER_KINDS, (failed, running, queued, flagged)):
        if count:
            return kind, count
    return None


@dataclass
class _Node:
    """A node of the tree-path trie. `name` is its own (possibly merged)
    part, `path` the full path its row is keyed by, `job` the label whose
    file this node is."""
    name: str
    path: str
    job: str | None = None
    children: dict[str, "_Node"] = field(default_factory=dict)


def _tree(entries: list[tuple[str, str]]) -> _Node:
    """The trie of the entries' tree paths, with D7's merging applied below
    the root (the root is not a path, so it never takes part in a merge).
    The node a tree path ends at is a leaf carrying `job`; a leaf never has
    children and never merges."""
    root = _Node("", "")
    for label, tree_path in entries:
        parts = tree_path.split("/")
        node = root
        for i, part in enumerate(parts):
            node = node.children.setdefault(part, _Node(part, "/".join(parts[:i + 1])))
        node.job = label
    for child in root.children.values():
        _merge(child)
    return root


def _merge(node: _Node) -> None:
    """Merge `node` with its only child while both are pure folders (D7).

    A job leaf never merges and is never merged into: its parent is its own
    folder. The merged node keeps its place and depth, so its `name` and
    `path` become `b/c`.
    """
    for child in list(node.children.values()):
        _merge(child)
    while (node.job is None and len(node.children) == 1
           and next(iter(node.children.values())).job is None):
        child = next(iter(node.children.values()))
        node.name = f"{node.name}/{child.name}"
        node.path = child.path
        node.children = child.children


def folders(entries: list[tuple[str, str]]) -> list[str]:
    """Every folder path of the tree after D7's merging, in tree order."""
    order: list[str] = []

    def walk(node: _Node) -> None:
        for child in node.children.values():
            if child.children:  # a file leaf is never a prefix of a tree path
                order.append(child.path)
            walk(child)

    walk(_tree(entries))
    return order


def _jobs_below(node: _Node) -> list[str]:
    """Every job label below `node`: its own when it is a file leaf, and the
    leaves' below it otherwise."""
    if node.job is not None:
        return [node.job]
    return [label for child in node.children.values() for label in _jobs_below(child)]


def folder_rollups(
    entries: list[tuple[str, str]],
    open_folders: set[str],
    statuses: dict[str, tuple[str, bool]],
) -> dict[str, tuple[str, int] | None]:
    """Every folder row's rollup, keyed by the folder path its row is keyed by
    (D5, D9, D10): `folder_rollup` for each folder of the tree, whether a fold
    shows it or not, so a caller can memoise a hidden folder's count and a
    reopened row shows what it now has. `statuses` maps a job's label to its
    status value and Attention flag, as `folder_rollup` takes them; a job they
    do not name -- one the scan has not parsed yet -- counts as nothing."""
    rollups: dict[str, tuple[str, int] | None] = {}

    def walk(node: _Node) -> None:
        for child in node.children.values():
            if child.children:
                rollups[child.path] = _folder_rollup(
                    child.path in open_folders,
                    any(not below.children for below in child.children.values()),
                    [statuses[label] for label in _jobs_below(child)
                     if label in statuses])
            walk(child)

    walk(_tree(entries))
    return rollups


def _cut(text: str, width: int) -> str:
    """D7: a text too long for the column is cut and ends in `…`."""
    return text[: width - 1] + "…" if len(text) > width else text


def _cut_tail(text: str, width: int) -> str:
    """The flat list's cut: a label too long for the job column keeps its
    own last characters behind a leading `…`, so jobs sharing a deep
    directory prefix stay distinguishable by the end of their labels."""
    return "…" + text[len(text) - width + 1:] if len(text) > width else text


def build_rows(entries: list[tuple[str, str]], open_folders: set[str],
               width: int = 40) -> list[Row]:
    """The tree's rows depth-first; children appear only below an open node
    (D7). A job is the file it is read from, under its directory's folder
    (D8): a folder row carries the marker and a slash, a file row two spaces
    where the marker would be. `holds_file` marks a folder that directly
    holds a file row, whose status cell stays empty while it is open (D10)."""
    rows: list[Row] = []

    def emit(node: _Node, depth: int) -> None:
        if not node.children:
            rows.append(Row(node.job, _cut("  " * depth + "  " + node.name, width),
                            depth, node.job, None, False))
            return
        is_open = node.path in open_folders
        marker = "▾ " if is_open else "▸ "
        rows.append(Row(folder_key(node.path),
                        _cut("  " * depth + marker + node.name + "/", width),
                        depth, None, node.path, is_open,
                        any(not child.children for child in node.children.values())))
        if is_open:
            for child in node.children.values():
                emit(child, depth + 1)

    for child in _tree(entries).children.values():
        emit(child, 0)
    return rows


def _subsequence(needle: str, haystack: str) -> bool:
    """True when every character of `needle` appears in `haystack` in order."""
    position = 0
    for char in haystack:
        if position < len(needle) and needle[position] == char:
            position += 1
    return position == len(needle)


def matches(label: str, shown_file: str, query: str) -> bool:
    """A job's search match: a case-insensitive subsequence of its label or
    its shown file."""
    query = query.lower()
    return (_subsequence(query, label.lower())
            or _subsequence(query, shown_file.lower()))


def match_rank(label: str, shown_file: str, query: str) -> int:
    """A job's place among the search's matches (search): 0 when the query
    sits in the label or the shown file as one contiguous piece, 1 when it
    only appears as a subsequence. The stable sort by this rank keeps each
    group in the entries' own order."""
    query = query.lower()
    return 0 if query in label.lower() or query in shown_file.lower() else 1


def _flat_rows(labels: list[str], width: int) -> list[Row]:
    """The flat list's rows: one per label, showing the end of a label too
    long for the job column and the whole of one that fits."""
    return [Row(label, _cut_tail(label, width), 0, label, None, False)
            for label in labels]


def sort_entries(
    entries: list[tuple[str, str]],
    query: str,
    shown_files: dict[str, str],
    statuses: dict[str, tuple[str, bool]],
    sort: tuple[str, bool] | None,
) -> list[tuple[str, str]]:
    """The flat list's entries in order: the search's matches, substring
    matches before subsequence-only ones when no sort is active, and ordered
    by the active `(column, reverse)` sort when one is. `statuses` maps a
    label to `(its status, flagged)`; an unknown label sorts as `not run`."""
    chosen = [entry for entry in entries
              if not query or matches(entry[0], shown_files.get(entry[0], ""), query)]
    if sort is None:
        return sorted(chosen, key=lambda entry: match_rank(
            entry[0], shown_files.get(entry[0], ""), query))
    column, reverse = sort
    if column == "job":
        key = lambda entry: entry[0]
    else:
        key = lambda entry: (
            status_rank(*statuses.get(entry[0], ("not run", False))), entry[0])
    return sorted(chosen, key=key, reverse=reverse)


def build_flat_rows(entries: list[tuple[str, str]], query: str,
                    shown_files: dict[str, str], width: int = 40) -> list[Row]:
    """The flat list while only a search is active: one row per job whose
    label or shown file matches `query`, in the entries' order, each row
    showing the job's full label, or its end when the column is too narrow
    for it."""
    chosen = sort_entries(entries, query, shown_files, {}, None)
    return _flat_rows([label for label, _ in chosen], width)


def build_view(entries: list[tuple[str, str]], open_folders: set[str],
               query: str, shown_files: dict[str, str], width: int = 40,
               sort: tuple[str, bool] | None = None,
               statuses: dict[str, tuple[str, bool]] | None = None) -> list[Row]:
    """The rows the jobs pane shows (search, sort): the tree only when neither
    a search nor a sort is active; the flat list otherwise, ordered by `sort`
    when one is."""
    if not query and sort is None:
        return build_rows(entries, open_folders, width)
    chosen = sort_entries(entries, query, shown_files, statuses or {}, sort)
    return _flat_rows([label for label, _ in chosen], width)


def _path_of(label: str, entries: list[tuple[str, str]]) -> str | None:
    """The tree path `label`'s entry carries, or None when it has none."""
    return next((path for entry_label, path in entries if entry_label == label), None)


def ancestors(label: str, entries: list[tuple[str, str]]) -> list[str]:
    """The folder paths (after D7's merging) that must be open for `label`'s
    file row to show, outermost first; its own folder is the last one (D10)."""
    path = _path_of(label, entries)
    if path is None:
        return []
    found: list[str] = []

    def walk(node: _Node) -> None:
        for child in node.children.values():
            if child.children and path.startswith(child.path + "/"):
                found.append(child.path)
                walk(child)

    walk(_tree(entries))
    return found


def folder_ancestors(path: str, entries: list[tuple[str, str]]) -> list[str]:
    """The folder paths (after D7's merging) strictly above folder `path`,
    outermost first."""
    return [folder for folder in folders(entries) if path.startswith(folder + "/")]


def own_folder(label: str, entries: list[tuple[str, str]]) -> str | None:
    """The folder row directly above `label`'s file row, or None at the top
    level (D10)."""
    above = ancestors(label, entries)
    return above[-1] if above else None


def row_path(row: Row, root: Path, tree_paths: dict[str, str],
             shown_files: dict[str, str]) -> Path | None:
    """The filesystem path a selected row names: the Shown file for a file
    row, the directory for a folder row, or None when the row names nothing.

    The path is rebuilt from the row's own label or folder, never from typed
    text, so it always sits inside `root`. A tree path that collides with
    another carries a display-only `` [stem]`` suffix; the shown file map
    rebuilds the real path without it, and a folder row's merged path is
    already its real directory."""
    if row.job is not None:
        tree_path = tree_paths.get(row.job)
        shown = shown_files.get(row.job)
        if tree_path is None or shown in (None, "-"):
            return None
        directory, _, _ = tree_path.rpartition("/")
        relative = f"{directory}/{shown}" if directory else shown
    elif row.folder is not None:
        relative = row.folder
    else:
        return None
    return root / relative
