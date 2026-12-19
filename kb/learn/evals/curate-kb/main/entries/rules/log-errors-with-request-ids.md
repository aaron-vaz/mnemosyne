---
name: "log errors with request ids"
description: "Logging rules for errors"
type: feedback
tags: [logging, operations]
status: active
---

When something goes wrong in a service, we write an error log line, and that error log line must always carry the request id. The request id is how we find the other lines of the same request. Without the request id an error log line is close to useless, so always put the request id on the error log line.

Use the field name request_id for it, the same name in every service, so that one search finds the lines of all services. Do not invent other names for the request id in a new service, because then the search misses lines.

We keep error logs for 14 days. After 14 days they are deleted by the log platform, so if you need an error for a longer investigation, copy the lines into the ticket before the 14 days pass.

Never log the request payload in an error line. The payload can hold personal data, and personal data in logs is a problem for us. Log the request id and the error text, not the payload.

**Why:** A search by request_id is the only fast way to follow a failing request across services.

**How to apply:** Every error log call has a request_id field and no payload.
