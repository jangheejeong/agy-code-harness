---
name: plan
description: Scope a non-trivial feature, refactor, or fix into measurable phases and acceptance criteria before code changes. Use for “계획 세워줘”, harness planning, or unsettled requirements; do not use for a trivial edit, factual answer, or review-only request.
---

# Plan

1. Identify the target repository and read its requirements and relevant existing plan.
   If the change alters a runtime flow (messages, requests, jobs) and no confirmed `sequence-brief` artifact exists yet, run `sequence-brief` first and plan from its confirmed work-plan tab.
2. Use `explorer` only when bounded code discovery will materially improve the plan.
3. Ask `planner` for the smallest testable phases, risks, non-goals, and observable done conditions.
4. Save the approved result to the target repository's `Plans.md`. Stop before implementation until the user approves it.
