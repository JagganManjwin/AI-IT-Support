# ADR-002: Approvals resume from the stored run, through a second graph

**Status:** accepted

## Context
A run that needs approval may wait for hours and must survive a restart. LangGraph offers interrupts with a checkpointer,
which would keep workflow state in a second place next to our own record of the run.

## Decision
Persist the typed `Run` after every node. The main graph ends when a run needs approval. Approving or rejecting starts a
second graph, `approval_gate → execute → validate → resolve | escalate`, from the stored run. Recording the decision is
one transaction that only succeeds while the run is waiting.

## Consequences
- One source of truth, easy to test, and no checkpointer to migrate.
- Of two simultaneous reviewers, exactly one wins; the other gets a conflict.
- Time passes between diagnosis and approval, so the executor checks the preconditions again on fresh telemetry. An
  approved action whose reason has gone is not run, and the case escalates.
