# Lens: docs

Find documentation and comments that this change makes false:

- READMEs, runbooks, examples, help texts, doc comments and code comments that describe the old behaviour.
- Commands, paths, config keys, flags and names that the change renames or removes but that the text still mentions. Search the whole tree.
- A new comment or doc that contradicts the code it describes.
- A new required setup step or option that no existing setup doc mentions.

Out of scope for this lens: missing docs for self-explanatory code, wording and grammar, bugs, tests and architecture.

Severity:

- `blocking`: following the text causes data loss or a security hole.
- `should_fix`: the text is now false and would mislead a user or a maintainer.
- `note`: the text is incomplete but not wrong.
