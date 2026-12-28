# Lens: architecture

Look at the shape of the change, not at single lines:

- Boundaries: a layer or module that now reaches into another one's internals, or logic in the wrong place.
- Coupling: new hidden dependencies, cycles, shared mutable state, duplicated sources of truth.
- API compatibility: changed signatures, contracts or error behaviour that existing callers rely on.
- Data compatibility: stored formats, schemas and messages that old data or an old version cannot read, and unsafe rollout or rollback order.

Name the caller, consumer or stored data that is affected. A preference for another design is not a finding.

Out of scope for this lens: line-level bugs, error handling, test coverage, style and docs.

Severity:

- `blocking`: breaks existing callers or data, or loses data during rollout.
- `should_fix`: a design problem that will cause defects or an expensive change later.
- `note`: a smaller structural improvement with a concrete benefit.
