"""app-shell toolkit: contract tests, run in every app that uses it."""
import re
import unittest
from pathlib import Path

THEME = Path(__file__).resolve().parents[3] / "web" / "src" / "toolkits" / "app-shell" / "theme.css"


class Look(unittest.TestCase):
    def test_every_colour_has_a_dark_one(self):
        css = THEME.read_text(encoding="utf-8")
        light, dark = css.split("@media (prefers-color-scheme: dark)", 1)
        colours = lambda s: set(re.findall(r"(--[\w-]+): #", s))
        self.assertEqual(colours(light), colours(dark.split("}\n  }", 1)[0]))

    def test_the_app_can_override_it(self):
        self.assertIn("@layer shell {", THEME.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
