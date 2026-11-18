# The scan route's waits are short

A step's `chemchi run` uses `--settle 1`, and a chunked conformer search is
waited on in one-hour chunks with no total cap.

The replaced chain's 3 s settle and 15 s poll were most of the 12.9 s it
added between jobs, measured on the benchmark pairs; the scan route starts
many more, smaller jobs, so a long settle is pure overhead. The route still
sees a program that died at once through `run`'s own exit status, so the
settle can be short. A CREST search can run for hours, so it is waited on in
chunks: a wait that times out while the job lives is run again, one progress
line per chunk, and there is no total cap.

Rejected: one wait with a long timeout (a signal cannot end it cleanly
between chunks); a short wait with a retry loop for the search (the chunked
wait already retries, with progress).
