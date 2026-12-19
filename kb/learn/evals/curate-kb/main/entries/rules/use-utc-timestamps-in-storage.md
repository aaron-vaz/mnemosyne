---
name: "use utc timestamps in storage"
description: "Store every timestamp in UTC with an explicit offset marker, convert to the local time zone only when a person reads it, and never store a naive local time in a column, a log line, a queue message or a cache key, because daylight saving shifts break ordering and joins"
type: feedback
tags: [data, time]
status: active
---

Store all timestamps in UTC.

**Why:** Local times repeat for one hour when daylight saving ends, so two rows can sort in the wrong order.

**How to apply:** Write UTC with an explicit Z marker. Convert in the view layer only.
