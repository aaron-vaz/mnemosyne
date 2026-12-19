---
name: "backup before schema change"
description: "Take a database backup before any schema change"
type: feedback
tags: [db, safety]
status: active
---

Before you run a migration that changes a table, take a full backup of the database.

**Why:** A bad migration is slow to undo.

**How to apply:** Run the backup job, check that the backup file exists, then run the migration.
