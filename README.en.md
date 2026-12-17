# Antigravity (AGY) Code Harness

A lightweight personal harness for Google Antigravity (`agy` CLI, Antigravity App, and IDE) that adds a consistent Plan → Work → Review → Release workflow without overriding Antigravity's defaults.

## Components

- 6 custom subagents (`.agents/agents/`): `explorer`, `planner`, `coder`, `tester`, `reviewer`, `documenter`
- 10 skills (`.agents/skills/`): `plan`, `work`, `review`, `release`, `setup`, `orchestrator`, `pr-walkthrough`, `sequence-brief`, `pr-wait`, `frontend-design`
- 3 safety hooks (`.agents/hooks/` + `.agents/hooks.json`): destructive shell command guard, secret-file write guard, and blocking PR body writes without `pr-walkthrough`
- Installer (`scripts/install.py`): symlinks canonical assets into `~/.gemini/config` and safely merges only the `agy-harness-safety` block into `hooks.json`

No lifecycle hook loops, disk retry counters, external `agy -p` phase runners, agent announcement hooks, or post-edit auto-lint hooks. Bounded retries are coordinated in-conversation by `orchestrator` using `send_message`.

## Recommended Flow

Small changes stay in the main conversation. For substantive or risky work:

```text
(sequence-brief when a flow changes) → plan → work → review → release
```

- `plan`: Writes scope, non-goals, and measurable acceptance criteria to `Plans.md`.
- `work`: Implements one approved phase with a focused diff (`tester` is optional).
- `review`: Runs one independent read-only pass across four lenses (spec, security, correctness/maintainability, performance/operability).
- `pr-walkthrough`: Builds a repository-read-only Korean PR explanation in CodeRabbit walkthrough structure (Walkthrough, migration, grouped Changes table, Sequence Diagrams, review effort, review focus, deployment); applies PR body updates via `--body-file` only after user confirmation (never posts PR comments).
- `sequence-brief`: Creates a standalone HTML sequence-diagram artifact (current flow, fixed flow, work plan) before work starts, then gets it reviewed and confirmed.
- `pr-wait`: Starts a background watcher after this session opens a PR; polls GitHub every 5 minutes until merge or close, spends no model tokens while quiet, and wakes the session only for new reviews, failed checks, or merge/close.
- `frontend-design`: Guides distinctive, intentional visual design, typography, and palettes for web UIs to avoid generic AI templates (adapted from `anthropics/skills`, Apache-2.0).
- `release`: Prepares docs, commit, push, or PR only on explicit user request.
- `orchestrator`: Coordinates end-to-end work and at most 3 review attempts including the first.

## Subagent Routing (Gemini 4)

| Role | Model (`model`) | Execution Policy (`commandExecutionPolicy`) | Purpose |
|---|---|---|---|
| Main (recommended) | `gemini-4-neon-medium` | - | Coordination and small direct edits |
| planner | `gemini-4-carbon-high` | `off` | Scope, risks, and acceptance criteria |
| reviewer | `gemini-4-carbon-high` | `sandbox` | Independent 4-lens review |
| coder | `gemini-4-neon-high` | `sandbox` | Implement one approved phase |
| tester | `gemini-4-neon-high` | `sandbox` | Optional independent verification |
| explorer | `gemini-4-argon-medium` | `sandbox` | Read-only codebase discovery |
| documenter | `gemini-4-argon-low` | `off` | Verified documentation sync |

## Install

```bash
git clone https://github.com/jangheejeong/agy-code-harness.git
cd agy-code-harness
python3 scripts/install.py --dry-run
python3 scripts/install.py
```

## Verify

```bash
python3 -m unittest discover -s tests -v
bash .agents/hooks/tests/run-tests.sh
```
