"""The jobs list's view state, apart from the terminal drawing it (D7, D8,
D10, search, sort).

`JobsList` owns the Job list, the Search query, the Sort choice, the folds,
the selected Label, the derived `jobtree` rows, the unthemed status fact each
job row shows, every folder row's rollup and the repaint memo of what the pane
has yet to rewrite. The Tree and the Flat list are its two shapes. It imports
no terminal library and does no theming: the application paints its rows,
themes the facts and keeps chronology. `rows(width)` takes the job-column
width rather than storing pane geometry.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from . import jobtree
from ..core.events import events
from ..core.job import Job

# Nothing recorded for a folder yet, as distinct from a recorded empty cell.
_NOT_RECORDED = object()


@dataclass
class JobRecord:
    """One Job's place in the list (D8, D9): the identity its rows are drawn
    from, and the last JobReport and cache offset the Scans hand over as data.
    One record per Job, so removing a Job is deleting its one record."""
    label: str
    shown_file: str
    tree_path: str | None = None
    report: object | None = None
    offset: int | None = None


def _shown_fact(status_value: str) -> tuple[str, str, bool]:
    """The unthemed status fact a Job row shows (D5): the short status
    text `jobtree.status_short` words, and the status value. Rows carry no
    Attention-flag marker, so the third element -- the flag the application
    once styled with -- is always False; a Job's flags show in its summary
    when it is opened. The application chooses the plain style from the value
    through `core.report.status_style_for`, the same rule a report's status
    takes."""
    return jobtree.status_short(status_value), status_value, False


class JobsList:
    """The Job list and the view state that fixes each one's place in it.

    It is the single owner of Search, Sort, folds, selection, the derived
    rows, the status fact each visible job row shows and the rollup each
    folder row shows; the application turns a fact into a themed cell and
    writes only the rows the list marks changed.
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
        # The tree's folds (D7, D8): which folder rows are open. The app sets
        # the starting folds -- the selected job's branch -- and after that
        # only the person, a focus, discovery and `E`/`W` change them.
        self.open_folders: set[str] = set()
        self.selected: str | None = None
        self._rows: list[jobtree.Row] = []
        self._shown_keys: set[str] = set()
        # The repaint memo (D5): the status value each Job row shows,
        # keyed by Label. It is recorded when a scan result is applied rather
        # than read from the live Job on paint, so a Job the scan has parsed
        # but not applied yet keeps showing READING. It lives
        # beside `records` because `entries` rebuilds those wholesale, and
        # survives folds, so a folder reopened shows current data without a
        # rescan; `remove` drops it with the Job's one record (ADR-0002).
        self._facts: dict[str, str] = {}
        # Every folder row's rollup (D5, D9): its most severe kind and that
        # kind's count, or None for a cell that shows nothing (D10), keyed by
        # folder path. It is the same memo as the job facts, recorded for the
        # folders a fold hides too, so a reopened row shows the count it now
        # has without a rescan.
        self._folder_facts: dict[str, tuple[str, int] | None] = {}
        # The row keys whose fact changed since the caller last took the set:
        # an applied scan marks a changed fact, and a build marks each row a
        # fold, search or sort newly revealed. A job row's key is its Label, a
        # folder row's `dir:<folder>`.
        self._changed: set[str] = set()
        # The job rows and the folders the last `rows(width)` showed, so a
        # later build can mark the ones it revealed.
        self._shown_jobs: set[str] = set()
        self._shown_folders: set[str] = set()
        # Each Job's place in the list is one record (D8, D9): its tree path
        # and shown file. `entries` rebuilds them, so removing a Job deletes
        # one record rather than popping several maps.
        self.records: dict[str, JobRecord] = {}

    def set_jobs(self, jobs: list[Job]) -> None:
        self.jobs = list(jobs)

    def add(self, job: Job) -> None:
        """Take in a newly discovered Job; `entries` records it next build."""
        self.jobs.append(job)

    def remove(self, label: str) -> bool:
        """Drop one Job and its one record (ADR-0002). Deleting the record
        takes its tree path, shown file, report and offset with it, and its
        cached fact, so no stale status can be repainted for a Job that is
        gone. Every folder above it may count one less, and a folder that held
        only it has no row any more, so the rollups are recorded afresh from
        the records left. Returns whether the Job was there."""
        self.records.pop(label, None)
        self._facts.pop(label, None)
        self._changed.discard(label)
        kept = [job for job in self.jobs if job.label != label]
        changed = len(kept) != len(self.jobs)
        self.jobs = kept
        if changed:
            self._record_folder_facts()
        return changed

    def offsets(self) -> dict[str, int | None]:
        """The cache offset the list last recorded for each Job, keyed by
        Label. The scan thread takes this snapshot, so it never reads the
        records the main thread owns."""
        return {label: record.offset for label, record in self.records.items()}

    def apply_discovery(self, new: list, removed: set) -> None:
        """Apply a discovery pair on the main thread (ADR-0002): each removed
        Label loses its one record, and the new Jobs join the list. A Job
        discovered later has its own folder opened here at once (D10), so it
        shows without the person folding anything; a top-level Job has no own
        folder to open. Deciding this from the list's own entries keeps the
        folds changed only by the list; the caller rebuilds the rows.

        One listing answers the whole batch: a walk that finds thousands of
        Jobs must not build the tree once per Job, and the folders they open
        are added in one set rather than a copy per Job (ADR-0050)."""
        for label in removed:
            self.remove(label)
        for job in new:
            self.add(job)
        if not new:
            return
        self.entries()
        own: set[str] = set()
        for job in new:
            record = self.records.get(job.label)
            if record is None or record.tree_path is None:
                continue
            folder = jobtree.folder_of(record.tree_path)
            if folder is not None:
                own.add(folder)
        if own:
            self.set_folds(self.open_folders | own)

    def apply_scan(self, batch, cheap=()) -> list:
        """Apply a batch of `(Label, JobReport)` scan results on the main
        thread, diffing each Job's previous report against the new one to
        return the events to announce. The cache offset crosses separately in
        `set_offsets`; the module never writes disk.

        `cheap` names the Jobs the same pass gave the cheap status:
        they raise no event, because a job event comes from a full read, but
        their rows carry the status all the same.

        A status event is raised for every Job read in full; a flag event
        only for the opened Job, whose summary shows its flags. A
        running Job that gains a flag while it is not opened raises nothing
        until it changes status.

        Also records the status fact each refreshed Job's row now shows, read
        from the live Job the scan has just updated -- the record is not
        rebuilt here -- and marks the rows whose fact changed. A Job no scan
        has given a status yet keeps no fact, so its row still reads READING.
        The folders' rollups are recomputed only when a fact actually moved:
        they are derived from the facts, so a batch that changed none cannot
        change a count (ADR-0050)."""
        raised = []
        jobs = {job.label: job for job in self.jobs}
        moved = False
        for label, report in batch:
            record = self.records.get(label)
            if record is None:
                continue
            for event in events(record.report, report):
                if event.kind != "flag" or label == self.selected:
                    raised.append(event)
            record.report = report
            if self._record_fact(label, jobs.get(label)):
                moved = True
        for label in cheap:
            if self._record_fact(label, jobs.get(label)):
                moved = True
        # The jobs below a folder decide its rollup, so a batch that moved a
        # status changes folder rows too -- including one a fold hides.
        if moved:
            self._record_folder_facts()
        return raised

    def _record_fact(self, label: str, job) -> bool:
        """Record and mark the status fact one Job's row now shows, if the
        Job is known to this list and has a status at all. The fact is the
        status alone: flags do not change a row. Returns whether the fact
        moved, so a caller can skip the work only a changed fact needs."""
        if job is None or not job.status_known:
            return False
        fact = job.status.value
        if self._facts.get(label) != fact:
            self._facts[label] = fact
            self._changed.add(label)
            return True
        return False

    def take_changed(self) -> set[str]:
        """The row keys whose fact changed since the last call, consuming the
        marks: a scan that moved a status or changed a folder's rollup, a fold
        that revealed a row, or a theme change that forced every fact out
        again. Reading `rows()` does not consume them, so a caller that only
        inspects the list cannot eat the pane's repaint."""
        changed, self._changed = self._changed, set()
        return changed

    def mark_all_changed(self) -> None:
        """Count every held fact as changed on the next hand-out, for a caller
        that must repaint the pane without a rescan: a theme change re-themes
        cells whose fact is unchanged (D7). A folder showing nothing has no
        colour to re-theme, so only the folders holding a count are marked."""
        self._changed |= set(self._facts)
        self._changed |= {jobtree.folder_key(folder)
                          for folder, fact in self._folder_facts.items()
                          if fact is not None}

    def _record_folder_facts(self) -> None:
        """Record every folder row's rollup from the job facts and mark the
        folders whose kind or count changed (D5, D9, D10). The tree paths the
        last `entries` build wrote name every folder, visible or hidden, so a
        scan records the count a fold will show. A folder first recorded as
        showing nothing marks nothing: an empty cell has nothing to rewrite."""
        entries = [(label, record.tree_path)
                   for label, record in self.records.items()
                   if record.tree_path is not None]
        rollups = jobtree.folder_rollups(entries, self.open_folders, self._facts)
        for folder, fact in rollups.items():
            previous = self._folder_facts.get(folder, _NOT_RECORDED)
            if previous == fact:
                continue
            if fact is not None or previous is not _NOT_RECORDED:
                self._changed.add(jobtree.folder_key(folder))
        for folder in set(self._folder_facts) - set(rollups):
            self._changed.discard(jobtree.folder_key(folder))
        self._folder_facts = rollups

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

    def opening(self, facts) -> str | None:
        """The Job the TUI opens on: the latest-started running
        Job when some running Job has a known start, else the newest-file
        running Job when only unknown-start Jobs run, else the Job with the
        newest file among all of them. None for an empty list.

        `facts` is one `(label, status, start, newest_file)` per Job in the
        list's order: its status value (None while no status is known), its
        liveness start time in epoch seconds (None when unknown) and the
        latest modification time across its input or job file and its log
        (None when it has neither). The query is pure: it touches no terminal
        and no filesystem, so the caller gathers and stats the facts.

        "Running" is the `running` status only. Start times are compared to
        the whole second; a tie goes to the newer file, and a further tie to
        the Job earlier in the list's order. A Job with no newest-file time
        ranks after every Job that has one. A running Job with an unknown
        start is never ranked against a known start: its log is always about
        "now", so its file time would always win."""
        rows = list(facts)
        running = [i for i, row in enumerate(rows) if row[1] == "running"]
        started = [(i, rows[i]) for i in running if rows[i][2] is not None]
        if started:
            best = max(started, key=lambda item: (
                int(item[1][2]),
                item[1][3] is not None,
                item[1][3] if item[1][3] is not None else 0.0,
                -item[0]))
            return best[1][0]
        candidates = running if running else list(range(len(rows)))
        best = None
        for i in candidates:
            row = rows[i]
            if best is None:
                best = row
            elif row[3] is not None and (best[3] is None or row[3] > best[3]):
                best = row
        return None if best is None else best[0]

    def entries(self) -> list[tuple[str, str]]:
        """Every job as `(label, tree_path)` for `jobtree` (D8): the file it
        is read from under its directory's folder. Two jobs that share a
        directory are labelled `<dir>/<stem>` and their files hang under the
        one folder; two entries that would share a tree path get the stem in
        brackets. Also rebuilds one record per Job, holding its path, shown
        file and the last report and offset the scans handed over.

        The directories are counted in one pass first: a tree of thousands of
        Jobs is listed on every rebuild, so asking "does another Job share
        this directory?" by scanning the list per Job would make the pane
        quadratic in the tree (ADR-0050)."""
        entries: list[tuple[str, str]] = []
        seen: set[str] = set()
        records: dict[str, JobRecord] = {}
        shares = Counter(job.state.path for job in self.jobs)
        for job in self.jobs:
            shared = shares[job.state.path] > 1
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

    def status_fact(self, label: str) -> tuple[str, str, bool] | None:
        """The unthemed status fact a Job's row shows (D5): its short
        status text, its status value and a flag that is always False, which
        the application styles. None when the list holds no fact for the
        Label -- the Job is not parsed yet, or it has been removed."""
        fact = self._facts.get(label)
        return None if fact is None else _shown_fact(fact)

    def facts(self) -> dict[str, tuple[str, str, bool]]:
        """The unthemed status fact each visible job row shows, keyed by Label
        (D5): `status_fact` for the rows the last `rows(width)` built. A
        visible row the list holds no fact for (its Job is not parsed yet) is
        absent, so the application keeps showing READING there."""
        return {row.job: self.status_fact(row.job) for row in self._rows
                if row.job is not None and row.job in self._facts}

    def folder_fact(self, folder: str) -> tuple[str, int] | None:
        """The unthemed rollup a folder row shows (D5, D9): its most severe
        kind among the jobs below it and that kind's count, or None when its
        cell shows nothing -- an open folder directly over a file row (D10),
        or nothing that needs a look. Recorded whether or not a fold shows the
        row, so it is current the moment the row is revealed."""
        return self._folder_facts.get(folder)

    def folder_facts(self) -> dict[str, tuple[str, int] | None]:
        """The unthemed rollup each visible folder row shows, keyed by the row
        key `dir:<folder>` (D5, D9): `folder_fact` for the folder rows the last
        `rows(width)` built, with None for a cell that shows nothing. A folder
        a fold hides is absent, as `facts` leaves out a hidden job row, so the
        application only writes the cells that are on screen."""
        return {row.key: self._folder_facts.get(row.folder)
                for row in self._rows if row.folder is not None}

    def rows(self, width: int) -> list[jobtree.Row]:
        """The visible list's rows (search, sort): the tree only when neither
        a search nor a sort is active; the flat list otherwise. Stores them
        and the set of keys they show, and returns them for the caller to
        paint. `width` is the job-column width. A row the build newly reveals
        -- the first time it shows, or after a fold, search or sort hid it --
        is marked changed, so the pane repaints it; every folder's rollup is
        recorded on the way, so a scan that changed a hidden folder's count is
        ready for the fold that shows it."""
        entries = self.entries()
        statuses = dict(self._facts)
        sort = None if self.sort_column is None else (self.sort_column, self.sort_reverse)
        self._rows = jobtree.build_view(
            entries, self.open_folders, self.query, self.shown_files(),
            width, sort, statuses)
        self._shown_keys = {row.key for row in self._rows}
        self._record_folder_facts()
        shown_jobs = {row.job for row in self._rows if row.job is not None}
        self._changed |= {label for label in shown_jobs - self._shown_jobs
                          if label in self._facts}
        self._shown_jobs = shown_jobs
        folder_keys = {row.folder: row.key for row in self._rows
                       if row.folder is not None}
        self._changed |= {key for folder, key in folder_keys.items()
                          if folder not in self._shown_folders
                          and self._folder_facts.get(folder) is not None}
        self._shown_folders = set(folder_keys)
        return self._rows

    @property
    def visible_rows(self) -> list[jobtree.Row]:
        """The rows the last `rows(width)` built, i.e. what the pane shows.
        Reading them does not build again: `successor` and the cursor restore
        both depend on the last view standing until the caller rebuilds."""
        return self._rows

    @property
    def shown_keys(self) -> set[str]:
        """The keys of the rows the last `rows(width)` built, so a caller can
        tell a revealed row from one a fold hides."""
        return self._shown_keys

    def jobs_under(self, folder: str, parsed_only: bool = True) -> list[Job]:
        """The jobs a folder row counts (D9): parsed ones still on disk. With
        `parsed_only` False, every job under the folder, which is what the
        folder row's Delete names and removes (delete)."""
        under = []
        for job in self.jobs:
            if not (job.status_known or not parsed_only):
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
