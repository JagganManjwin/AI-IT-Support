---
description: Full verification pass against the docs
---

Run and report, without fixing anything unless I ask:

1. `make lint`, `make test` (with coverage), `make demo`. Report pass/fail counts and coverage for `governance/`.
2. Check the acceptance matrix in `docs/SCENARIOS.md §3` against the demo output, row by row.
3. Check the invariants in `docs/DATA_MODEL.md §3` and the rules in `CLAUDE.md` → “Non-negotiable engineering
   rules”. For each rule, say how the code enforces it and which test proves it. Flag any that are only enforced
   by convention.
4. List gaps against the “Definition of done” in `CLAUDE.md`.

Output a table: Check · Status · Evidence (file:line or test name) · Gap.
