# The standalone test runner stays

## Status

Accepted.

## Context

The suites are 1,134 tests across area files under `tests/`, run by
`tests/run_all.py`. Each test file is a standalone script: it holds its tests,
an ordered `TESTS` list and its `SLOW_TESTS` list, and its `check` calls print
a pass or fail line. The runner in `tests/support/runner.py` selects, times
and runs them over worker processes, and every run ends with `N failure(s)`.

pytest would give automatic collection, fixtures and a wider ecosystem. It
would also add a test-only dependency to a project whose core and CLI are
deliberately standard-library only, and the `check` contract is not a test
framework's: a `check(label, ok, detail)` records a human-readable label and
detail, and the tests and their failure messages are written for that shape.
Moving 1,134 tests to assertions would rewrite every test body for no
behavioural gain, against the split's rule that tests move verbatim.

## Decision

Keep the standalone runner and `tests/run_all.py` instead of adopting pytest.

## Consequences

- A test run needs no test framework: Python, the package's dependencies and
  the extras the suites already use (amended 2026-11-16, below).
- The ordered `TESTS` list stays explicit: a new test must be added to it, and
  a name not listed never runs.
- `tests/run_all.py` discovers files by name, so a new area file needs no
  registration, while a single file can be run alone with the same
  `--fast`, `--jobs` and name-pattern arguments.
- Every run's contract is one final `N failure(s)` line with a matching exit
  status, which CI and people read the same way.

## Amended 2026-11-16: RDKit is a dependency

This file said "The core and CLI still need no third-party package". The
package now depends on RDKit, so the core and the CLI may import it (ADR 0058);
only `core/remote_helper.py` is standalone standard library. The decision
itself, the standalone runner, is unchanged.
