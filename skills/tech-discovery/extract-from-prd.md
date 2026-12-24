# Tech Discovery from a PRD or Requirements Doc

Read the whole PRD first: summary, motivation, user stories, functional and non-functional requirements, success metrics, constraints and dependencies.

| Section | Take from the PRD | Leave out |
|---------|-------------------|-----------|
| Background | Summary, "why now", current state, who is affected, strategic context | Requirements, solution |
| Problem Statement | Pain points, gaps between current and desired state, as bullets | Fixes, repeated background |
| Requirements | All functional and non-functional requirements, constraints, coexistence or migration needs | How to implement them |
| References | The PRD, user research, existing architecture docs, diagrams | |

Put cross-cutting requirements under `#### General`, then one `####` category per component or area:

```markdown
## Requirements

#### General
* Every upload is scanned before anyone else can download it

#### Sharing
* Owners can set an expiry date on a shared link
```

Present Background, Problem Statement and Requirements for review before designing the solution.
