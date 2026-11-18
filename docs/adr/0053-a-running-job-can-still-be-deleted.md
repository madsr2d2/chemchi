# A running job can still be deleted, after a warning

Amends ADR 0003.

ADR 0003 made a job that may still be running -- running, quiet or queued, or
with a live driver -- undeletable from the jobs pane: `d` opened a warning-only
popup whose `⏎` did nothing. That protected a live ORCA from losing the files it
is writing, but it also took the decision away from the person: a stale
`calc.out` that keeps a status looking live, a wrapped process, or a job the
person is about to restart could hold a whole folder hostage, with no way to
remove it from the TUI.

The person pointing at a row and confirming is the act ADR 0003 already trusts,
and the warning has been read by the time they press `⏎` again. So a target
that may still be running now warns in the same popup and still confirms: the
border reads `⏎ delete anyway · esc cancel`, and the message names the Job and
its status, or the count of the folder's jobs that may still be running. `esc`
still cancels and removes nothing. Every other rule is unchanged: the
deletion is permanent, a folder row removes the directory and everything under
it, a symlink row is unlinked rather than followed, a remote root still
refuses, and the agent-facing commands still refuse to write or delete a job
that may still be running (`refuse_if_running`).

The risk accepted is that ORCA keeps running with its open files unlinked on
Linux, so its later writes go to inodes nothing can reach, and the process may
keep consuming cores until it ends or the person stops it. The warning is the
whole guard; the TUI does not stop the job for the person, because stopping is
`chemchi stop`, a separate act on a job they may want to keep watching.

Rejected: a second typed confirmation (the person already read the warning,
and a typed word in a row action is friction without a new fact); keeping the
warning-only popup for a live driver pid but confirming a merely running status
(the person cannot tell which guard fired from the row, and both mean "this may
still be writing"); and deleting only the folder's resting jobs and leaving the
running ones behind, which is neither what the folder row names nor something
the person can see it did.

The guard is `test_the_tui_deletes_a_running_job_after_a_warning`.
