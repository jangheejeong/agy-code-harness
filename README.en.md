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

## Subagent Routing

| Role | Model (`model`) | Execution Policy (`commandExecutionPolicy`) | Purpose |
|---|---|---|---|
| Main (recommended) | `gemini-4-neon-medium` / `gemini-4-neon-high` | - | Coordination and small direct edits |
| planner | `pro` | `off` | Scope, risks, and acceptance criteria |
| reviewer | `pro` | `sandbox` | Independent 4-lens review |
| coder | `inherit` | `sandbox` | Implement one approved phase (inherits main Neon) |
| tester | `inherit` | `sandbox` | Optional independent verification (inherits main Neon) |
| explorer | `flash` | `sandbox` | Read-only codebase discovery |
| documenter | `flash_lite` | `off` | Verified documentation sync |

Antigravity custom subagent frontmatter accepts abstract model tiers (`pro`, `inherit`, `flash`, `flash_lite`). Run main sessions on **Gemini 4 Neon** so `coder`/`tester` inherit it while `planner`/`reviewer` use `pro` and `explorer`/`documenter` use `flash`/`flash_lite`.

## Install

```bash
git clone https://github.com/jangheejeong/agy-code-harness.git
cd agy-code-harness
python3 scripts/install.py --dry-run
python3 scripts/install.py
```

On a clean machine that does not need legacy workspace cleanup, you can install `.agents/plugin.json` as a native Antigravity plugin instead (use either `install.py` or `agy plugin install`, not both, to avoid duplicate hook execution):

```bash
agy plugin install https://github.com/jangheejeong/agy-code-harness/tree/main/.agents
```

## Verify

```bash
python3 -m unittest discover -s tests -v
bash .agents/hooks/tests/run-tests.sh
agy plugin validate --strict .agents
```
