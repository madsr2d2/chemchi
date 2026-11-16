# The panes render the job's last published snapshot

The scan thread holds a job's lock while it reads the job's output, and the
parsed record it writes is full of deques and lists it appends to
(`points`, `scf_iterations`, `tail`, the IRC rows and the rest). Iterating one
of them while the thread appends raises. Until now `update_detail` took the
lock with `blocking=False` and, when the scan held it, skipped the render; the
scan re-rendered when it finished, and an agent's focus kept its request pending
and retried because the pane had not been given the job. A pane could therefore
stay on the previous tick's content for as long as a read took, and a request
could wait on a render that was only skipped.

The scan thread now publishes what the panes read. After a full read, and while
it holds the job's lock, it copies the job (`Job.publish`): the parsed record's
containers are copied, recursively through the facts it holds, and the job's own
status, flags, input and file geometry come across with it. The copy is a
`JobSnapshot`, assigned to `job.snapshot` as one reference, so a reader holding
it sees one read's state and never takes the job's lock. The interface renders
the job's snapshot: the summary's report, the chart's series, the geometry
pane's atoms and QM region, the pane's title and the view document all read it.
A job never read, or one whose full state was dropped, has no snapshot and shows
its cheap status as before.

What the snapshot shares, deliberately: a geometry's atoms (the parser replaces
a list, never changes one, and a pending edit recognises the geometry it was
made on by that list's identity), and the path views the panes cache, which
stay on the live job so a snapshot per read does not rebuild a path the files
have not changed. A record inside a copied container (a geometry point, a
docking guest) is copied too, because the parser fills the newest one in place
while its cycle prints: its energy lands a read after its coordinates. A record
the read did not change keeps the copy the last snapshot held, so a pane that
follows a point by identity sees a new object only when the point changed, and
one record is one copy wherever the state names it. What stays
on the live job: identity. The pane's session, the chart's selection and a
pending edit name the live `Job`; only their reads of geometry, QM region and
series go to the snapshot, so a selection is not lost when a new snapshot
replaces the last.

Not changed: `_scan_lock`'s skip of an overlapping scan, which is a scan path,
and the reads the geometry pane makes outside a render (a mode's displacement
vectors, a drawing worker's bond orders), which still read the live job.

The scan's decisions moved into `tui/scan.py`, which imports no Textual: the
read order, the cheap or full choice, the release choice, the discovery's
new-and-gone diff and the cost document. An agent's focus request is checked,
matched to its job and waited for in `tui/focus.py`, and the view document is
built from plain values in `tui/viewdoc.py`; neither imports Textual. The
application keeps the worker thread, `call_from_thread`, the widgets, and the
reading of values off the chart and the geometry session.
