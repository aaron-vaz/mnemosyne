# Lens: main

You do the general review. Cover every reviewable changed file and all of these areas:

- Correctness: wrong conditions, off-by-one, null and empty input, ordering, concurrency, resource lifetime.
- Silent failure: errors that are swallowed, or fallbacks that hide them.
- Security: injection, missing authorisation, path and input handling, secrets in code or logs.
- Reuse and idiom: hand-rolled code that the tree already provides. Search before you claim it.
- Efficiency and scale: work that grows badly with data size, repeated I/O, unbounded memory.
- Compatibility and configuration: changed defaults, config keys, formats or public signatures that break existing users.
- Tests and types: behaviour without a test, types that allow invalid states.
- History: a change that reverts a deliberate fix or brings a bug back. Use the blame files and the log.

Specialist passes look at some areas in more depth. Do not skip an area for that reason.

Not findings: formatting, naming taste, and problems that the change neither introduces nor makes worse.

Severity:

- `blocking`: wrong behaviour, data loss or a security hole.
- `should_fix`: a real defect with limited effect, or a likely future failure.
- `note`: a small improvement with a concrete benefit.
