"""The default team ndl ships: well formed, and each helper's kind of work is one the app defines (cloud only, local only, or both)."""
import unittest
from pathlib import Path

from server import assistant
from server.toolkits.ai_assistant import team

ROOT = Path(assistant.ROOT)


class Shipped(unittest.TestCase):
    def setUp(self):
        self.crew = team.load(ROOT / "nowhere", ROOT / "team")

    def test_two_helpers_and_the_skill_they_share(self):
        self.assertEqual({a["name"] for a in self.crew["agents"]}, {"explainer", "reviewer"})
        self.assertEqual([s["name"] for s in self.crew["skills"]], ["ndl-volumes"])
        reviewer = next(a for a in self.crew["agents"] if a["name"] == "reviewer")
        self.assertIn("ndl-volumes", reviewer["instructions"])

    def test_they_read_only_and_name_a_kind_of_work_that_resolves_in_every_case(self):
        for a in self.crew["agents"]:
            self.assertEqual(set(a["tools"]), {"Read", "Grep", "Glob"}, a["name"])
            self.assertIn(a["model"], assistant.TIERS, a["name"])
            self.assertEqual([x for x in [a["extra"]] if x], [])
        for tier, starts in assistant.TIERS.items():
            for offered in (["claude:sonnet"], ["ollama:qwen4:35b"], ["openai:gpt-4o", "ollama:gemma4:26b"], ["google:gemini"]):
                self.assertTrue(any(o.startswith(x) for x in starts for o in offered), (tier, offered))


if __name__ == "__main__":
    unittest.main()
