# Delete from the jobs pane, person-only and confirmed

_Amended by ADR 0053: a job that may still be running is warned about but can
still be deleted, once the person insists._

orcamon's commands never delete a job's results -- `clean` removes only a job's
own scratch files -- and the skill tells an agent to delete job files only
after listing exactly which paths and getting the person's explicit yes. Adding
`d` to the jobs pane lets a person remove a selected row outright, which
retires the blanket rule that orcamon never deletes job files. We judged a
person pointing at one row and confirming it to be a different act from an
agent running a command: the command-side rule stands unchanged, the TUI
deletes only the selected file or folder after a confirmation popup, and no
`orcamon rm` command is added, so the agent-facing contract is untouched.

The deletion is permanent rather than a move to a trash: the rescan and the
remote mirror understand only the tree they walk, and a hidden trash would
raise its own questions, so `unlink` and a recursive removal are the honest
operations. A folder's removal walks every entry so it can remove each one and
report a count and the first reason for any it cannot, rather than abort on the
first refusal and leave the rest silent; it then rescans regardless, so a
directory only partly removed is visible. A job that may still be running, or a
folder holding one, is warned about (ADR 0053 amends this: the popup names the
Job or the count and still confirms) and a remote root is refused, since
deleting there would only touch the local
mirror while the next sync restores the file. A file row deletes just its shown
file, leaving the job to re-point at its input or vanish on the next rescan; a
folder row deletes that directory and everything under it. A symlink row is
unlinked, never followed, so a link out of the tree removes only the link and a
linked directory is never walked into.
