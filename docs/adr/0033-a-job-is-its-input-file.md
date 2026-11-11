# A job is its input file, not its directory

A job is one `<stem>.inp` that reads as an ORCA input; `opt.inp` and `freq.inp`
in one directory are two jobs. The listing, the labels and every command read
a job by that file.

The earlier rule took a directory as the job: one stem per directory, `job`
when present, otherwise the first alphabetically. A directory holding
`opt.inp` and `freq.inp` then showed one of them and silently hid the other,
so a finished frequency job could be invisible behind the optimisation beside
it. Reading the input file is also what every other command needs -- the
stem, the program and the run types are all in the file -- so the directory
rule only added a name that could disagree with the job.

Rejected: keeping the directory rule with a warning when a directory held
more than one input (the person cannot act on it, and the hidden job stays
hidden); naming every input `job` (ORCA's own `_D` displaced inputs would be
jobs too).
