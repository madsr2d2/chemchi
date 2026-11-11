# The cheap status reads the end of a job's log

A list row's status is read from the last `TAIL_BYTES` of the job's log, fed
to the program's own parser state and decided by the same status rule the
full read asks; the log is read end to end only when its summary, phase or
convergence is wanted.

Reading each output end to end for the list cost minutes of one core after a
parser change, on the measured tree of 64 jobs and 667 MB of output, and a
busy interpreter every few seconds for rows whose only fact is the status.
The tail keeps one status rule and one parser, so a termination or crash
marker is never recognised by a second copy of the rule; it can only miss a
marker that sits before the tail. By decision a crash marker before the tail
is not seen, so a log that crashed and later printed a normal termination
reads finished cheaply and failed from a full read; and a CREST
`received SIGTERM` line before the tail is not seen, so the abnormal-
termination line after it reads failed cheaply and stopped from a full read.
A job the liveness says is alive gets no cheap status at all.

The memo is keyed by the log's identity, so an unchanged log costs one `stat`
per call; the status itself is recomputed from the memo, the liveness and the
clock every time, because QUIET depends on the output's age.

Rejected: a per-row cache of the status alone (it goes stale with the clock);
recognising the termination markers with a second, cheap regex set (two rules
that can disagree).
