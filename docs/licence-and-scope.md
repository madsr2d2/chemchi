# Licence and scope

Part of the chemchi manual; the front door is [README.md](../README.md).

## ORCA, xtb and CREST are not included

chemchi ships no part of ORCA, xtb or CREST, and never downloads, installs or
redistributes them. It runs the binary you installed, in your own account,
under your own licence; `run` resolves the path and execs it. RDKit is
different: it is a BSD-licensed Python dependency, installed with chemchi, not
an engine.

That matters because ORCA is not open source. It is licensed by FACCTs and the
MPI für Kohlenforschung, free of charge for academic and private use only: work
for, with, or sponsored by a for-profit organization needs a commercial licence,
and so does a contract calculation for a third party. xtb and CREST are
LGPL-3.0. chemchi is not affiliated with, or endorsed by, FACCTs or the MPI für
Kohlenforschung.

The ORCA licence also governs the output ORCA writes, which it calls DATA: it
may be shared only for academic purposes, and software built on it must carry
the licence's conditions. So chemchi's tests, examples and documentation use
synthetic output only — never a real job's `.out` — and no command rewrites an
output file.

## The ORCA licence reading, and what it asks of chemchi

Read 2026-10-24 against the ORCA end-user licence agreement, version June 2025,
shipped as `EULA_ORCA_2025.pdf` with ORCA 6.1.1.

This is a reading, not legal advice: a maintainer read the EULA and wrote down
the clauses that touch chemchi. A lawyer's review would test the interpretation
and answer the questions at the end, which stay open.

Every licence claim on this page sits in the table below, against the clause it
comes from. The README carries what a person needs at install time; `CONTRIBUTING.md`
carries what a contributor and an agent must not do. This page records why those
rules exist.

## The clauses that bind chemchi

| Clause | What the EULA says | What chemchi does against it |
| --- | --- | --- |
| §1b | ACADEMIC PURPOSE excludes research and development for, with, or sponsored by a for-profit organisation, and results made available free of charge to one. | chemchi neither grants nor widens a purpose; it runs the copy the person already licensed, so the purpose stays the person's under §2. This page and the README say ORCA is for academic and private use only. |
| §1c | SOFTWARE includes its documentation. | No ORCA manual text is copied: the README, the skill and this page are chemchi's own words, and tests use synthetic outputs. |
| §1e, §1f | DATA is everything ORCA generates; a DATABASE is a collection of DATA. | No real output enters the repository. The tests build synthetic trees, and a distribution guard rejects an `.out`, `.log`, `.hess` or `.gbw` in the built sdist or wheel. |
| §2 | Use is limited to ACADEMIA for academic purposes and to PRIVATE USE. | chemchi execs the copy the person installed under that person's own licence and adds no use of its own; the README states the limit and links this page. |
| §3a | No transfer, loan, rent, sub-licence, reproduction or public availability of the SOFTWARE. | No ORCA, xtb or CREST binary, vendored module or downloader ships or is fetched. A distribution guard rejects a binary or a licence-less artifact, and a source guard rejects a download host or an install command naming ORCA. |
| §3b | Contract calculations for third parties need every partner licensed. | chemchi performs and arranges no contract calculation; a person who runs one remains responsible for every partner's licence. |
| §3c | DATA may be shared with third parties only for academic purposes; journal publication is expressly permitted. | Real session transcripts stay private and are never published. This page says what DATA may be shared, and the distribution guard rejects a transcript in an artifact. |
| §3d | DATA shared into a collection must carry the copyright notice, a reference to the EULA and the §7 warranty disclaimer. | chemchi publishes no collection of DATA, and keeps real output out of anything published. |
| §3e | Any software using DATA, even partly, must be used subject to the EULA's conditions. | A repository rule keeps real output out of a fixture, example, README sample or skill file, so the package is not software built on DATA; the tests build synthetic outputs instead. |
| §3g | No use of SOFTWARE or DATA for machine learning outside academic purposes. | chemchi neither trains on DATA nor ships a model or training code. |
| §3h, §3i, §3j | No reverse engineering, no transfer outside the Agreement's scope, no removing copyright marks. | chemchi parses ORCA's text output, copies a user's own files between that user's machines, and opens a new output rather than editing one; it removes no copyright mark. |
| §4 | Ownership is unaffected when the licensee combines the SOFTWARE with their own programs. | chemchi is the licensee's own program and claims no rights in ORCA. |
| §5 | A published result cites the ORCA 6.0 reference; a patent arising from the use must be notified to SGK. | chemchi publishes no computational result of its own; a person who publishes one carries the citation and the notice. |

The repository keeps the two guards in `tests/test_docs.py`: one builds the
sdist and wheel and inspects every member, the other scans the package source
for a download host or an install command naming ORCA. Both fail with the file
and the clause, so a careless commit cannot move the boundary silently.

## Open questions

These are the questions a person must settle before the repository is public.
They stay unanswered here; an agent must not invent an answer.

1. Does an agent-driven run change the position for an academic group?
2. Is a recording of a real job shown to demo the tool "sharing DATA" under §3c,
   or does promoting a tool fall outside the academic purpose, making a
   synthetic system the safe demonstration?
3. Do the transcripts, or a scrubbed digest of them, become a DATABASE under
   §1f, and so need the §3d notice if published?
4. Is "chemchi" with descriptive use of "ORCA" acceptable, and does FACCTs
   publish trademark guidance?
5. Would FACCTs welcome a wrapper, and is a short note to them worth sending
   before the first release?
6. Should the commercial-use paragraph above be checked by a lawyer before a
   company relies on it?
