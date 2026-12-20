---
name: work
description: Implement or continue one approved plan phase with a focused diff and proportional tests. Use for `/work` or an approved phase; do not use when requirements are unsettled, only review is requested, or release actions are needed.
---

# Work

1. Verify the target phase and acceptance criteria in `Plans.md`. When the phase alters a runtime flow (messages, requests, jobs), verify a confirmed `sequence-brief` artifact exists before delegating to `coder` (reuse an already-confirmed artifact as is, and skip it for review-fix rounds).
2. Ask `coder` to implement only that phase and run focused checks. Do not require red/green commits or push from the agent.
3. The same `coder` then runs its refactoring pass, following the "Refactoring pass" rules in `coder.md` (phase diff only, no behavior change, no commit or git-based revert, skipped for trivial diffs and review-fix rounds; uses `refactoring-patterns` if installed or built-in SLAP/Stepdown cleanup otherwise). Do not ask for a second pass.
4. Use `tester` only for meaningful behavior, integration boundaries, regressions, or unverified edge cases.
5. Report the changed files, checks, refactorings applied, and remaining risk. Stop at the phase boundary.

Standalone `work` performs one phase and does not own review retries.
