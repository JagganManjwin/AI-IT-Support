# ADR-001: Governance is pure, deterministic code

**Status:** accepted

## Context
Something has to decide whether a proposed action may touch a device. An LLM could judge this too, but it can be argued
with, its answers vary, and its reasoning can't be audited rule by rule.

## Decision
Sixteen rules, each a pure function of one `GovernanceContext` that holds every input, including the current time. No
I/O, clock, randomness or model calls. All rules run every time and the most restrictive effect wins. Thresholds are in
`config/policies.yaml`; the rules are code. G-01 to G-04 can't be disabled, in the loader, the model or the engine.

## Consequences
- The same inputs always give the same verdict. A test rebuilds a decision from its audit record alone.
- Every rule has its own tests, and the employee's words can't talk their way past policy.
- A rule that raises an exception blocks: failing open would be the worst possible default.
- New situations need a code change and a test. For a safety boundary, that friction is wanted.
