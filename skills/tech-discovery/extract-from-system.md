# Tech Discovery for a System Enhancement

## Analyse the current system first

Read its architecture docs and code, and ask the user what they leave unclear: what it does today, who uses it, its major components and known limitations.

## Write the delta

- **Background:** what the system does and for whom, why it needs to change, which systems and teams are involved.
- **Problem Statement:** current limitations and the new capabilities needed.
- **Requirements:** new behaviour, changed behaviour, backward compatibility, migration or coexistence. Group by new component and changed component.

Present these for review before designing the solution.

## Design against what exists

When exploring alternatives, settle how the change integrates, what has to migrate, the compatibility strategy and any period where old and new run together.

- **Proposed Solution:** separate subsections for new and changed components, then an `### Integration` subsection on how they work together.
- **Tasks:** include migration scripts, coexistence support, compatibility work and, where the requirements call for it, removal of the old behaviour.
- **References:** existing architecture docs and current implementation, plus the enhancement requirements.
