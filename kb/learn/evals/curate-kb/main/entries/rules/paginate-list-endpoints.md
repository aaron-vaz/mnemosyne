---
name: "paginate list endpoints"
description: "Every list endpoint returns pages of at most 100 items with a cursor for the next page, never the whole list, because an unbounded list answer grows with the data, times out under load and makes clients hold the whole list in memory"
type: feedback
tags: [api, design]
status: active
---

Every list endpoint returns pages of at most 100 items and a cursor for the next page.

**Why:** An unbounded list times out when the data grows.

**How to apply:** Add a limit and a cursor parameter to each list endpoint.
