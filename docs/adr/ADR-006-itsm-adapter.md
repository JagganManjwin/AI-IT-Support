# ADR-006: ITSM behind an adapter

**Status:** accepted

## Context
Enterprise support lives in a ticketing system. A portfolio project can't require a licence, and a safety decision must
not depend on whether a ticketing API is up.

## Decision
One protocol with two implementations: SQLite by default, and the ServiceNow Table API for a free developer instance.
Every call is best effort. If an incident can't be opened remotely, a local one with a `LOC` prefix is opened instead,
and later updates for that run stay local.

## Consequences
- A ticketing outage is audited and changes neither the verdict nor the outcome. A test proves it for every scenario.
- Contract tests pin the method, path, query and body of each ServiceNow call.
- Incidents opened locally during an outage are not copied to ServiceNow afterwards.
- Creating an incident is retried once, as specified. If the first request timed out after the server had acted, that
  can open a duplicate.
