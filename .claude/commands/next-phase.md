---
description: Plan and build the next phase from docs/BUILD_PLAN.md
---

1. Read `PROGRESS.md` and work out the next unfinished phase in `docs/BUILD_PLAN.md`.
2. Re-read the docs that phase depends on (see `CLAUDE.md` → “Read these before writing code”).
3. Present a plan: the files you’ll create or change, the tests that prove each acceptance criterion, and any
   ambiguity with the choice you propose. Wait for approval.
4. Implement with tests. Run `make lint test` (and `make demo` from Phase 7 on) until green.
5. Update `PROGRESS.md`, commit with a conventional commit message, and give a summary of five lines or fewer. Stop.

$ARGUMENTS
