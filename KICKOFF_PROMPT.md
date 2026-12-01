# Kickoff prompt — paste into Claude Code

## Setup (once)

```bash
mkdir autoresolve && cd autoresolve && git init
# copy this kit in: CLAUDE.md, PROGRESS.md, docs/ (with docs/assets/target-architecture.png), .claude/commands/
claude
```

Use plan mode (Shift+Tab) for the first message.

---

## Prompt 1 — kickoff

```
You're building AutoResolve, a governed agentic IT support system and a serious portfolio project.
Everything you need is in this repo: CLAUDE.md (rules, stack, definition of done) and docs/ (PRD,
architecture, data model, governance, scenarios, integrations, API & UI, testing, build plan).
docs/assets/target-architecture.png is the enterprise target architecture we are reproducing without
vendor access: endpoints are simulated with injected fault scenarios (no VMs), and ITSM is local or
a ServiceNow developer instance.

Do this now:
1. Read CLAUDE.md and every file in docs/ in the order CLAUDE.md lists, and look at the architecture image.
2. Reply with:
   - a 5-line summary of the system in your own words (I'll use it to check you understood it)
   - a list of contradictions, gaps or risky assumptions you found in the docs, each with the
     resolution you propose
   - your plan for Phase 0 and Phase 1 from docs/BUILD_PLAN.md: the files you'll create and the tests
     that prove each acceptance criterion
3. Don't write code until I approve the plan.

Ground rules for the whole build: work one phase at a time; tests alongside code; never weaken a
governance rule or threshold to make something pass; offline mode must always work with no network
and no API keys; at the end of each phase run make lint test, update PROGRESS.md, commit, give a
summary of 5 lines or fewer, and stop.
```

## Prompt 2 — after you approve the plan

```
Approved. Build Phase 0 and Phase 1, then stop.
```

## Prompt 3 onward — each next phase

```
/next-phase
```

(or `continue with Phase N`)

## Useful mid-build prompts

| When | Prompt |
|---|---|
| Before Phase 4 | `Phase 4 is the centrepiece. Before coding, show me the rule function signatures, the make_ctx fixture, and the list of 32+ test names.` |
| After Phase 7 | `/verify` |
| A test is failing and the fix looks like loosening a rule | `Don't change governance behaviour. Explain which doc requirement and which code disagree, and propose fixes to the code or the test fixture only.` |
| Before Phase 9 | `Before wiring any data, show me a static mock of Overview and Run detail using the tokens in API_AND_UI.md §2.3. Aim for a calm, dense, consulting-grade look.` |
| LLM mode | `Set AUTORESOLVE_LLM_PROVIDER=anthropic with my key from .env, run make eval PROVIDER=anthropic, and summarise the failures from the report.` |
| End | `/verify`, then: `Write the README and DEMO_SCRIPT exactly per CLAUDE.md and BUILD_PLAN Phase 10. Use real numbers from the latest eval reports only.` |
| New idea | `/add-scenario Outlook crash loop caused by a corrupt OST file` |
