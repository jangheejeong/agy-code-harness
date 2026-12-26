import json
import os
import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
AGENTS = {
    "planner": ("pro", "off"),
    "reviewer": ("pro", "sandbox"),
    "coder": ("inherit", "sandbox"),
    "tester": ("inherit", "sandbox"),
    "explorer": ("flash", "sandbox"),
    "documenter": ("flash_lite", "off"),
}
SKILLS = (
    "plan",
    "work",
    "review",
    "release",
    "setup",
    "orchestrator",
    "pr-walkthrough",
    "sequence-brief",
    "pr-wait",
    "frontend-design",
)


def frontmatter(path):
    source = path.read_text()
    header = source.split("---", 2)[1]
    return {
        key: value.strip().strip('"')
        for key, value in re.findall(r"^([A-Za-z0-9_-]+):\s*(.+)$", header, re.M)
    }


class ContractTests(unittest.TestCase):
    def test_agent_model_and_policy_routing(self):
        for name, expected in AGENTS.items():
            with self.subTest(agent=name):
                path = ROOT / ".agents/agents" / "{}.md".format(name)
                metadata = frontmatter(path)
                self.assertEqual(
                    (metadata["model"], metadata["commandExecutionPolicy"]),
                    expected,
                )
                self.assertEqual(metadata["subagent"], "true")
                self.assertEqual(metadata["mainAgent"], "false")
                self.assertNotIn("tools", metadata)
                self.assertRegex(
                    path.read_text(),
                    r"(?i)(?:do not|never)[^\n.]*invoke subagents",
                )
        self.assertIn(
            "read-only inspection",
            (ROOT / ".agents/agents/explorer.md").read_text(),
        )
        self.assertIn(
            "read-only git/test inspection only",
            (ROOT / ".agents/agents/reviewer.md").read_text(),
        )

    def test_skills_have_clear_trigger_boundaries(self):
        for name in SKILLS:
            with self.subTest(skill=name):
                metadata = frontmatter(ROOT / ".agents/skills" / name / "SKILL.md")
                description = metadata["description"]
                self.assertIn("Use", description)
                self.assertIn("do not", description)
        release = frontmatter(ROOT / ".agents/skills/release/SKILL.md")
        self.assertIn("explicit user invocation", release["description"])
        release_body = (ROOT / ".agents/skills/release/SKILL.md").read_text()
        self.assertIn("pr-wait", release_body)

    def test_pr_walkthrough_skill_and_reference_template_contract(self):
        skill_path = ROOT / ".agents/skills/pr-walkthrough/SKILL.md"
        template_path = ROOT / ".agents/skills/pr-walkthrough/references/walkthrough-template.md"
        self.assertTrue(template_path.is_file())
        skill_text = skill_path.read_text()
        self.assertLessEqual(len(skill_text.splitlines()), 60)
        self.assertIn("./references/walkthrough-template.md", skill_text)
        template_text = template_path.read_text()
        for heading in (
            "## 유즈케이스",
            "## Walkthrough",
            "## 마이그레이션",
            "## Changes",
            "## Sequence Diagram(s)",
            "## Estimated code review effort",
            "## 봐 주셨으면 하는 곳",
            "## 배포",
        ):
            self.assertIn(heading, template_text)
        metadata = frontmatter(skill_path)
        self.assertEqual(metadata["name"], "pr-walkthrough")
        self.assertIn("Use", metadata["description"])
        self.assertIn("do not", metadata["description"])

    def test_review_has_four_lenses_and_one_retry_owner(self):
        reviewer = (ROOT / ".agents/agents/reviewer.md").read_text()
        for lens in (
            "Spec correctness",
            "Security",
            "Correctness and maintainability",
            "Performance and operability",
        ):
            self.assertIn(lens, reviewer)
        coder = (ROOT / ".agents/agents/coder.md").read_text()
        self.assertIn("SLAP", coder)
        self.assertIn("Stepdown", coder)
        self.assertIn("SLAP/Stepdown", reviewer)
        review = (ROOT / ".agents/skills/review/SKILL.md").read_text()
        orchestrator = (ROOT / ".agents/skills/orchestrator/SKILL.md").read_text()
        self.assertIn("one read-only pass", review)
        self.assertIn("Only `orchestrator`", review)
        self.assertIn("at most three total attempts", orchestrator)

    def test_only_three_safety_hooks_remain(self):
        hooks = json.loads((ROOT / ".agents/hooks.json").read_text())
        self.assertEqual(set(hooks), {"agy-harness-safety"})
        safety = hooks["agy-harness-safety"]
        self.assertEqual(set(safety), {"PreToolUse"})
        commands = [
            handler["command"]
            for entry in safety["PreToolUse"]
            for handler in entry["hooks"]
        ]
        self.assertEqual(
            commands,
            [
                "./hooks/block-destructive.sh",
                "./hooks/protect-secrets.sh",
                "./hooks/require-pr-walkthrough.sh",
            ],
        )
        for cmd in commands:
            rel = cmd[2:] if cmd.startswith("./") else cmd
            hook_path = ROOT / ".agents" / rel
            self.assertTrue(hook_path.is_file(), f"missing hook: {hook_path}")
            self.assertTrue(os.access(hook_path, os.X_OK), f"hook not executable: {hook_path}")

    def test_active_instructions_do_not_reference_claude_or_retired_runtime(self):
        active = [ROOT / ".agents/hooks.json"]
        active.extend(ROOT.glob(".agents/agents/*.md"))
        active.extend(ROOT.glob(".agents/skills/*/SKILL.md"))
        active.extend(ROOT.glob(".agents/skills/*/references/*.md"))
        source = "\n".join(path.read_text() for path in active)
        for forbidden in (
            "CLAUDE_PROJECT_DIR",
            "claude -p",
            "record-verdict",
            "enforce-loop",
            "loop-state",
            "HARNESS_RUN_PHASE",
            "run_phase.py",
        ):
            self.assertNotIn(forbidden, source)

    def test_plugin_manifest_matches_active_assets(self):
        plugin = json.loads((ROOT / ".agents/plugin.json").read_text())
        self.assertEqual(plugin["name"], "agy-code-harness")
        self.assertTrue(plugin.get("version"))
        self.assertTrue(plugin.get("description"))

        discovered_agents = sorted(
            path.stem for path in (ROOT / ".agents/agents").glob("*.md")
        )
        self.assertEqual(discovered_agents, sorted(AGENTS))

        discovered_skills = sorted(
            path.parent.name
            for path in (ROOT / ".agents/skills").glob("*/SKILL.md")
        )
        self.assertEqual(discovered_skills, sorted(SKILLS))

        self.assertTrue((ROOT / ".agents/hooks.json").is_file())

    def test_user_docs_are_lean_and_match_the_active_contract(self):
        docs = [ROOT / "README.md", ROOT / "README.en.md", ROOT / "HARNESS.md"]
        source = "\n".join(path.read_text() for path in docs)
        for expected in (
            "gemini-4-neon",
            "`pro`",
            "`inherit`",
            "`flash`",
            "`flash_lite`",
            "네 관점",
            "3",
            "~/.gemini/config",
            "agy plugin install",
            "pr-walkthrough",
            "frontend-design",
        ):
            self.assertIn(expected, source)
        self.assertNotIn("gemini-4-argon", source)
        self.assertTrue((ROOT / ".agents/skills/frontend-design/LICENSE.txt").is_file())
        self.assertLessEqual(len((ROOT / "README.md").read_text().splitlines()), 110)
        self.assertLessEqual(len((ROOT / "HARNESS.md").read_text().splitlines()), 150)


if __name__ == "__main__":
    unittest.main()
