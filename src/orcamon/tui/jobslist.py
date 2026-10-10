"""The jobs list's view state, apart from the terminal drawing it (D7, D8,
D10, search, sort).

`JobsList` owns the Job list, the Search query, the Sort choice, the folds,
the selected Label and the derived `jobtree` rows. The Tree and the Flat list
are its two shapes. It imports no terminal library and does no theming: the
application paints its rows, themes them and keeps chronology. `rows(width)`
takes the job-column width rather than storing pane geometry.
"""
from __future__ import annotations

from dataclasses import dataclass

from . import jobtree
from ..core.events import events
from ..core.job import Job
from ..core.status import Status


@dataclass
class JobRecord:
    """One Job's place in the list (D8, D9): the identity its rows are drawn
    from, the short status facts the list shows, and the last JobReport and
    cache offset the Scans hand over as data. One record per Job, so removing a
    Job is deleting its one record."""
    label: str
    shown_file: str
    tree_path: str | None = None
    status: str = ""
    flagged: bool = False
    report: object | None = None
    offset: int | None = None


def job_needs_a_look(job: Job) -> bool:
    """D2: whether the folders above `job` start open -- a job that is not at
    rest, or one carrying any attention flag."""
    return (job.status in (Status.RUNNING, Status.STALLED, Status.QUIET,
                           Status.QUEUED, Status.FAILED, Status.STOPPED)
            or bool(job.flags))


class JobsList:
    """The Job list and the view state that fixes each one's place in it.

    It is the single owner of Search, Sort, folds, selection and the derived
    rows; the application reads the rows out, paints them and themes them.
    """

    def __init__(self) -> None:
        self.jobs: list[Job] = []
        # The search box's live query (search): while non-empty the pane
        # shows the flat list of matching jobs instead of the tree.
        self.query = ""
        # The column header the person last clicked and which way it sorts
        # (sort): the pane is flat while a search OR a sort is active.
        self.sort_column: str | None = None
        self.sort_reverse = False
        # The tree's folds (D7, D8): which folder rows are open. D2 decides
        # the starting folds once, at the first scan after which every job is
        # parsed (`folds_decided`); after that only the person, a focus and
        # `E`/`W` change them.
        self.open_folders: set[str] = set()
        self.folds_decided = False
        self.selected: str | None = None
        self._rows: list[jobtree.Row] = []
        self._shown_keys: set[str] = set()
        # Each Job's place in the list is one record (D8, D9): its tree path,
        # shown file and short status facts. `entries` rebuilds them, so
        # removing a Job deletes one record rather than popping several maps.
        self.records: dict[str, JobRecord] = {}

    def set_jobs(self, jobs: list[Job]) -> None:
        self.jobs = list(jobs)

    def add(self, job: Job) -> None:
        """Take in a newly discovered Job; `entries` records it next build."""
        self.jobs.append(job)

    def remove(self, label: str) -> bool:
        """Drop one Job and its one record (ADR-0002). Deleting the record
        takes its tree path, shown file, status, report and offset with it, so
        no parallel per-Job maps are popped in step. Returns whether the Job
        was there."""
        self.records.pop(label, None)
        kept = [job for job in self.jobs if job.label != label]
        changed = len(kept) != len(self.jobs)
        self.jobs = kept
        return changed

    def offsets(self) -> dict[str, int | None]:
        """The cache offset the list last recorded for each Job, keyed by
        Label. The scan thread takes this snapshot, so it never reads the
        records the main thread owns."""
        return {label: record.offset for label, record in self.records.items()}

    def apply_discovery(self, new: list, removed: set) -> None:
        """Apply a discovery pair on the main thread (ADR-0002): each removed
        Label loses its one record, and the new Jobs join the list."""
        for label in removed:
            self.remove(label)
        for job in new:
            self.add(job)

    def apply_scan(self, batch) -> list:
        """Apply a batch of `(Label, JobReport)` scan results on the main
        thread, diffing each Job's previous report against the new one to
        return the events to announce. The cache offset crosses separately in
        `set_offsets`; the module never writes disk."""
        raised = []
        for label, report in batch:
            record = self.records.get(label)
            if record is None:
                continue
            raised += events(record.report, report)
            record.report = report
        return raised

    def set_offsets(self, offsets: dict) -> None:
        """Record the cache offset each Job was last written at or restored
        from, keyed by Label. The scan sends this after it saves, so a later
        scan skips a job whose cache is already current."""
        for label, offset in offsets.items():
            record = self.records.get(label)
            if record is not None:
                record.offset = offset

    def set_query(self, query: str) -> None:
        self.query = query

    def cycle_sort(self, column: str) -> bool:
        """The `s`/`a` keys and a header click: sort by `column` A→Z /
        needs-a-look-first, a second application reverses it, a third returns
        to the tree (sort). Returns whether a sort is active, i.e. whether the
        rebuild should show the top of the list."""
        if self.sort_column == column:
            if self.sort_reverse:
                self.sort_column = None
                self.sort_reverse = False
            else:
                self.sort_reverse = True
        else:
            self.sort_column = column
            self.sort_reverse = False
        return self.sort_column is not None

    def clear_sort(self) -> None:
        """`esc` on the table: with a sort active, leave it (sort)."""
        if self.sort_column is None:
            return
        self.sort_column = None
        self.sort_reverse = False

    def set_folds(self, open_folders: set[str]) -> bool:
        """Replace the open folders (D7, D8); True when they changed, so the
        caller rebuilds."""
        if open_folders != self.open_folders:
            self.open_folders = open_folders
            return True
        return False

    def open_folder(self, folder: str) -> bool:
        return self.set_folds(self.open_folders | {folder})

    def close_folder(self, folder: str) -> bool:
        return self.set_folds(self.open_folders - {folder})

    def toggle_folder(self, folder: str) -> bool:
        return self.set_folds(self.open_folders ^ {folder})

    def open_all_folders(self) -> bool:
        return self.set_folds(set(jobtree.folders(self.entries())))

    def close_all_folders(self) -> bool:
        return self.set_folds(set())

    def select(self, label: str) -> bool:
        """Show `label`'s job, opening the folders above it first (D8).
        Returns whether a fold changed, so the caller rebuilds; the selected
        Label is set either way."""
        needed = set(jobtree.ancestors(label, self.entries()))
        changed = not needed <= self.open_folders
        if changed:
            self.open_folders |= needed
        self.selected = label
        return changed

    def entries(self) -> list[tuple[str, str]]:
        """Every job as `(label, tree_path)` for `jobtree` (D8): the file it
        is read from under its directory's folder. Two jobs that share a
        directory are labelled `<dir>/<stem>` and their files hang under the
        one folder; two entries that would share a tree path get the stem in
        brackets. Also rebuilds one record per Job, holding its path, shown
        file and short status facts."""
        entries: list[tuple[str, str]] = []
        seen: set[str] = set()
        records: dict[str, JobRecord] = {}
        for job in self.jobs:
            shared = any(other is not job and other.state.path == job.state.path
                         for other in self.jobs)
            if not shared:
                dir_label = job.label
            elif "/" in job.label:
                dir_label = job.label.rsplit("/", 1)[0]
            else:
                dir_label = "."
            tree_path = (job.shown_file if dir_label == "."
                         else f"{dir_label}/{job.shown_file}")
            if tree_path in seen:
                tree_path = f"{tree_path} [{job.state.stem}]"
            seen.add(tree_path)
            entries.append((job.label, tree_path))
            old = self.records.get(job.label)
            records[job.label] = JobRecord(
                label=job.label, shown_file=job.shown_file, tree_path=tree_path,
                status=job.status.value, flagged=bool(job.flags),
                report=None if old is None else old.report,
                offset=None if old is None else old.offset)
        self.records = records
        return entries

    def shown_files(self) -> dict[str, str]:
        """Each Job's Shown file, keyed by Label (D9)."""
        return {label: record.shown_file for label, record in self.records.items()}

    def tree_paths(self) -> dict[str, str]:
        """Each Job's tree path, keyed by Label (D8), absent when it has none."""
        return {label: record.tree_path for label, record in self.records.items()
                if record.tree_path is not None}

    def status_fact(self, label: str) -> tuple[str, bool] | None:
        """A Job's status value and whether it carries an attention flag,
        unthemed; None when the Label is not in the list (D5)."""
        record = self.records.get(label)
        return None if record is None else (record.status, record.flagged)

    def rows(self, width: int) -> list[jobtree.Row]:
        """The visible list's rows (search, sort): the tree only when neither
        a search nor a sort is active; the flat list otherwise. Stores them
        and the set of keys they show, and returns them for the caller to
        paint. `width` is the job-column width."""
        entries = self.entries()
        statuses = {label: (record.status, record.flagged)
                    for label, record in self.records.items()}
        sort = None if self.sort_column is None else (self.sort_column, self.sort_reverse)
        self._rows = jobtree.build_view(
            entries, self.open_folders, self.query, self.shown_files(),
            width, sort, statuses)
        self._shown_keys = {row.key for row in self._rows}
        return self._rows

    @property
    def shown_keys(self) -> set[str]:
        return self._shown_keys

    def jobs_under(self, folder: str, parsed_only: bool = True) -> list[Job]:
        """The jobs a folder row counts (D9): parsed ones still on disk. With
        `parsed_only` False, every job under the folder, which is what the
        folder row's Delete names and removes (delete)."""
        under = []
        for job in self.jobs:
            if not (job.parsed or not parsed_only):
                continue
            record = self.records.get(job.label)
            if record is not None and record.tree_path is not None \
                    and record.tree_path.startswith(folder + "/"):
                under.append(job)
        return under

    def successor(self, removed: set) -> str | None:
        """The job row the cursor moves to when the selected job is removed
        (ADR-0002): the next job row still in the pane, else the previous,
        else None for the placeholder."""
        order = [row.job for row in self._rows if row.job is not None]
        if self.selected not in order:
            return None
        i = order.index(self.selected)
        after = next((label for label in order[i + 1:] if label not in removed), None)
        if after is not None:
            return after
        return next((label for label in reversed(order[:i]) if label not in removed), None)

    def decide_folds(self) -> bool:
        """D2, D10: the first scan after which every job is parsed opens every
        job's own folder, the folders that hold a job to look at, and those
        above the selected job. After this, only the person, a focus and
        `E`/`W` change folds. Returns whether the folds changed."""
        open_folders: set[str] = set()
        entries = self.entries()
        for job in self.jobs:
            own = jobtree.own_folder(job.label, entries)
            if own is not None:
                open_folders.add(own)
            if job_needs_a_look(job):
                open_folders.update(jobtree.ancestors(job.label, entries))
        if self.selected is not None:
            open_folders.update(jobtree.ancestors(self.selected, entries))
        self.folds_decided = True
        return self.set_folds(open_folders)
