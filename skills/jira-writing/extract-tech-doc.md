# Jira Issue from a Tech Discovery Document

Read the whole document first: background, requirements, proposed solution, tasks and references. Then distil it; don't copy its task list.

## Sections

| Section | Take from the doc | Leave out |
|---------|-------------------|-----------|
| Background | Problem and current pain, business value, systems and teams involved, dependencies, transition or coexistence periods | Detailed requirements, implementation steps |
| Tech hints | Architecture decisions, data model and schema links, integration patterns (events, API calls), constraints | Task lists, restated requirements, anything the doc did not decide |
| Acceptance Criteria | Requirements, success criteria, end-to-end flows, integration points, data quality rules | Every subtask or endpoint, nice-to-haves |
| Reference | The source doc, plus the few requirement docs and diagrams it relies on | Every link in the doc |

Skip Tech hints when the doc is purely requirements, the implementation is straightforward, or the detail belongs in subtasks.

Acceptance criteria are outcomes, not tasks:
- Not "Implement a mutation to save comments". Write "Comments can be saved and read back through the API".
- Not "Create a notification service". Write "Users are notified when their export is ready".

## Title and tag

Name the specific capability with an action verb ("Add bulk export for saved reports", not "Add export feature"). Suggest a tag and let the user confirm: `[Backend]` for service work, `[Frontend]` for UI only, the feature area if the doc uses one throughout, `[Epic]` for many subtasks, otherwise none.

## Framing

| Pitfall | Fix |
|---------|-----|
| Compressing too much | Keep enough context to understand the scope |
| Missing integration context | Say which systems and teams are involved |
| Committing to API, class or field names | Describe the capability and cite existing names only as references. Ask whether names in the doc are decisions or placeholders, and keep decided contracts |
| Adding engineering detail the doc lacks (feature flags, rollout, caching) | Include only what was decided |
| Misframing ownership | Confirm whether the service is the new system of record, an extension, an enrichment of an existing pattern or a temporary workaround |
| Writing implementation work while feasibility is open | Frame it as a spike: "Investigate whether..." |
| Silent legacy-path treatment in a migration | State in the AC what happens to the legacy path (preserved, changed, deprecated or removed) and when |
