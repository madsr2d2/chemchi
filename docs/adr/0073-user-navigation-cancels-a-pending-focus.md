# User navigation cancels a pending focus

## Status

Accepted.

## Context

A pending own-draft focus (`w`) or agent `chemchi focus` request waits in the
TUI until the target job is discovered, its status is known, its first full
read publishes a snapshot (and a pair's second job is parsed), and the
geometry pane is mounted. Previously, two bugs broke interactive control
during that wait:

1. Selecting another job while a focus waited did not cancel the pending
   request, so the next focus check pulled selection back to the pending
   target.
2. Pending waits for an unread first job or an absent geometry pane had no
   expiry check, and expiring an unknown-status job printed `"None not found"`,
   while terminal receipts depended on a detail render completing.

## Decision

- **The person's navigation wins.** Deliberately selecting another job by
  keyboard, mouse click on a job row, a search or sort that changes the
  selected job, or pressing `b` cancels any pending own-draft or agent focus
  request once and leaves the person's navigation in place.
- **Provenance stays explicit.** Programmatic selection, rebuilds, cursor
  restoration, transient `RowHighlighted` events from table mutations,
  discovery/removal fallbacks, same-job clicks, unrelated keys, geometry
  picks, and folder-only movement do not cancel a pending focus.
- **One absolute deadline.** Every accepted pending request carries one
  absolute `FOCUS_WAIT_S` deadline from claim/creation once the TUI is live
  (state transitions never reset it) across absent, unknown-status,
  first-unread, second-unread, and missing-pane states, refusing with a
  truthful state-specific reason at expiry. (During the TUI's initial startup
  first pass, expiry waits until that pass finishes, keeping long-tree startup
  focus intact.)
- **Receipts never wait on a render.** Agent cancellation publishes
  `ok: false` with `"cancelled because you selected another job"` (and pair
  `beside` echo) directly to the view file even when detail cannot render or
  the geometry pane is absent. Own-draft cancellation notifies that the draft
  was written but not shown, preserves draft files, and leaves the last
  completed agent receipt untouched.
- **No rollback over navigation.** Pending-focus scan holds live separately
  from an already-shown pair's retention, so cancellation or expiry drops only
  pending retention and never overwrites a previously completed `b` target or
  already-shown pair.

## Consequences

- Interactive browsing and `b` always take precedence over background draft
  or agent focus waits, and `chemchi focus` gets an immediate exit-2 receipt
  instead of timing out.
- No view/focus JSON key set or CLI `--timeout` semantics change.
