# Lens: conventions

Check the change against the written rules of this repository. The base docs are the only standard.

- Read the base docs that apply to each changed folder. A nested file applies to its own folder.
- Every finding quotes the rule and names the base doc that holds it.
- If there are no base docs, or no rule is broken, return no findings. Do not invent conventions from your own preference or from habit.

Out of scope for this lens: bugs, tests and design that no written rule covers.

Severity:

- `blocking`: the change breaks a rule that the docs mark as mandatory and that protects behaviour, data or security.
- `should_fix`: any other clear break of a written rule.
- `note`: a soft recommendation that the change does not follow.
