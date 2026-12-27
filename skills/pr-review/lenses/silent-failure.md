# Lens: silent-failure

Find places where the change lets something fail without anyone noticing:

- Errors caught and ignored, logged only, or replaced by a default, an empty value or `null`.
- Catch clauses broad enough to swallow programming errors or cancellation.
- Fallbacks and retries that hide the real failure or report success.
- Unchecked return codes, exit statuses, partial writes and un-awaited asynchronous work.
- A check that passes when its input is missing or unreadable.

Read the callers: a swallowed error is only a problem if someone needs to know about it.

Out of scope for this lens: general logic bugs, style, tests, docs and architecture.

Severity:

- `blocking`: a hidden failure that causes wrong behaviour, data loss or a security hole.
- `should_fix`: a failure that is hard or impossible to diagnose.
- `note`: the error is handled, but its report loses useful context.
