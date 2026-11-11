# Status is where a job is in its life; findings are a separate list

`Status` answers one question -- running, queued, quiet, finished, failed,
stopped or not run -- from evidence about the job's life, first match wins.
Whether the chemistry is good is `attention()`, a separate list of findings,
and a finished job can carry any number of them.

The two were once one answer, and it was wrong: ORCA's normal-termination
line was shown as a green "converged", so an optimisation that hit MaxIter
and then ran the frequencies it was asked for, finding nine imaginary modes,
read as a success. ORCA terminating normally says the program finished, not
that the chemistry did.

Status also called every job "crashed" whose process was gone and whose
output had no termination line. A job killed by a person, by a time limit or
by a lost node did not crash -- ORCA reported no error -- and on a cluster
login node, where the compute node's processes cannot be seen, every running
job would have read "crashed". That case is STOPPED, and a liveness source
that cannot tell (`alive is None`) never produces it.

Rejected: a single status word per job (the two questions have different
answers); grading convergence by searching the whole output (still one word
for two questions, and it cannot see a job that has not finished).
