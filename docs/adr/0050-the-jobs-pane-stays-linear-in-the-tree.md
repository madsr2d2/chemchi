# The jobs pane stays linear in the size of the tree

The jobs list rebuilt its rows by listing every Job, and that listing asked,
per Job, whether another Job shared its directory by scanning the whole list
again: quadratic in the number of Jobs. A reaction's exploration writes one
folder per scan stage, so a tree the TUI watches can hold thousands of Jobs;
the pane then froze the main thread for seconds on every rebuild -- the start,
every fold, every search key, and every scan batch that renamed a row. The
scan worker pushes its batches to the main thread and waits for each one
(`call_from_thread`), so a slow apply also stretched every pass: a tree of
7 233 Jobs reported 16.4 s passes whose slowest job parse was 0.4 ms.

Measured on that tree (a reaction's `scratch/explore/` beside the repository's
own jobs), headless, same cache, before and after:

| | before | after |
| --- | --- | --- |
| first rows on screen | 240.6 s | 2.97 s |
| `JobsList.apply_discovery` (7 233 new Jobs) | 238.5 s | 0.9 s |
| one row rebuild (worst) | 16.9 s | 0.22 s |
| `E` open every folder (14 947 rows) | 30.4 s | 0.83 s |
| one search keystroke | 10-17 s | 0.21 s |

On the 4 019-Job tree the listing itself (`JobsList.entries`) fell from 3.8 s
to 22 ms; 15.4 M `Path` comparisons became one `Counter`.

Four rules keep it linear, and each one is the answer to "what costs a pass
over the tree, rather than a pass per Job":

- The listing counts the directories once, up front, so "does another Job
  share this directory?" is a lookup rather than a scan of the list.
- Discovery opens the folder of every new Job from the one listing it already
  builds. The folder above a file row is that tree path's own directory
  (`jobtree.folder_of`): D7's merging only collapses chains of folders, so a
  merged folder keeps the deepest path, and the trie walk `ancestors` does to
  answer the same question must not run once per Job.
- The pane rebuilds at most once per scan pass. A Job that gains its log
  names another file mid-pass (D9), and that waited for the pass to end
  rather than rebuilding every row on each batch a pass pushes.
- A batch recomputes the folders' rollups only when a Job's fact actually
  moved, since the rollups are derived from those facts.
- A pass pushes the cheap statuses it computes on the same
  `PROGRESS_APPLY_S` interval as its full reads, rather than keeping the
  cheaper ones to its end: the first pass over a large tree reads a 64 KB tail
  of every log (`TAIL_BYTES`, ADR-0034), which is 27 s of work for 7 233 Jobs.
  Off the main thread that is invisible, but held to the end it left every row
  on READING: the measured tree showed 187 statuses at 4 s and all 7 233 at
  43 s, with the pane responsive throughout.

Rejected: throttling the scan tick or the batch interval, which leaves the
work quadratic and only makes the pane repaint less often; caching the rows
between rebuilds, which does not help a fold or a search key, the very
actions that change them; dropping D10's auto-open so a new Job's folder stays
folded, where the cost was the per-Job tree build, not the opening; and
marking a removed Job's row dim instead of dropping it (ADR-0002).

The guards are `test_the_jobs_list_stays_linear_in_the_job_count`, which pins
the number of state reads a listing and a discovery batch make per Job on a
3 000-Job tree, and `test_the_jobs_pane_rebuilds_once_a_pass_ends`.

Removed: `jobtree.own_folder(label, entries)`, replaced by
`jobtree.folder_of(tree_path)`.
