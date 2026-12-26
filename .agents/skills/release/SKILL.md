---
name: release
description: Prepare an already reviewed change for commit, push, release notes, or a pull request. Use only after explicit user invocation and approval; do not activate automatically, implement unfinished work, bypass review, merge automatically, or publish outside the authorized scope.
---

# Release

Only execute this skill when the user explicitly requests release preparation.

1. Verify the current change is the exact change approved by the reviewer and all required checks passed.
2. Update only documentation affected by verified behavior; use `documenter` when useful.
3. Stage only the approved files, then commit, push, or open a PR only within the user's explicit authorization. Write any PR body with `pr-walkthrough` first and pass it with `--body-file`; the `require-pr-walkthrough` hook blocks `gh pr create` and body edits otherwise.
4. Right after `gh pr create` succeeds, automatically start `pr-wait` for that PR without waiting to be asked (pass `--gh-user` when the repository uses a non-default `gh` account).
5. Report the commit and PR (and the one-line `pr-wait` watcher status when a PR is created). Merge requires separate authorization.
