# Lens: tests

Judge whether the tests would catch a mistake in this change:

- A behaviour change for which no test would fail if the change were reverted. Search the existing tests before you claim this.
- Untested edge and error paths that the change introduces.
- Assertions on implementation details instead of behaviour, or assertions that cannot fail.
- Tests that are skipped, focused, flaky by construction (time, order, shared state) or weakened by the change.

For each finding, name the input and the wrong result that would pass unnoticed.

Out of scope for this lens: bugs in the production code itself, style, docs and architecture.

Severity:

- `blocking`: a test change that hides wrong behaviour, data loss or a security hole.
- `should_fix`: important behaviour or an error path with no test that would fail.
- `note`: a weak assertion or a minor edge case.
