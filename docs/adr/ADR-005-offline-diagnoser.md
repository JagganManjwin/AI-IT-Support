# ADR-005: An offline diagnoser as a first-class provider

**Status:** accepted

## Context
Reviewers should be able to run everything without a key. CI must not call a paid, variable service. And an LLM's value
can only be judged against something.

## Decision
A deterministic rule engine implements the same intake and diagnosis interfaces as the LLM. It is the default. If an LLM
fails, the run escalates; the rules take over only if `AUTORESOLVE_LLM_FALLBACK=offline` says so, and the audit trail
records it.

## Consequences
- Tests, CI, demo and console all work offline.
- `make eval` gives a baseline to compare a model with.
- The rules were written with the scenarios in view, so their scores are a regression baseline, not a benchmark.
- The rules propose prohibited actions when asked to. Refusing is governance's job, and this shows it doing that job.
