# The parser's prefilters and its largest-block rule

`feed_line` checks two compiled prefilters before it tries the marker and
cycle-banner regexes: almost nothing in an ORCA log matches them. On the
measured 249,401-line output, the cycle banner matched 85 times and the
crash, QM2-error and eigenvalue markers not at all, yet every pattern was
tried on every line -- about 13 `re.search` calls a line, 3.2 million to
parse 16.6 MB. A pattern whose literal is missing from its prefilter stops
matching silently, so `orcamon.validate` drives the whole path, prefilter
included, over one marker per field.

A multilayer job prints three identically headed coordinate blocks per cycle:
the full system, then the QM-region-only subset twice. Keeping whichever was
printed last kept the subset and dropped every other layer, so the parser
keeps the largest block of the cycle instead: the full system is a superset
of any QM-region subset, so it is always the biggest.

The frequency and geometry block state machines cannot sit behind a prefilter
-- each needs its own flag checked on every line -- so they share one
`strip()` rather than each computing its own.

Rejected: no prefilter (measured above); keeping the last coordinate block
(it drops the layers); a prefilter per regex (more code than the two group
prefilters, and the same silent-miss risk).
