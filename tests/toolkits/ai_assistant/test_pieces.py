"""pieces.py: a Markdown document changed one piece at a time, never breaking the rest."""
import tempfile
from pathlib import Path
import unittest

from server.toolkits.ai_assistant import pieces as blocks, team

DOC = """---
name: writer
description: Drafts.
---
# Rules

Intro paragraph
over two lines.

- First rule.
- Second rule,
  wrapped.
  - a nested point
- Third rule.

## Code

```
- not a rule
# not a heading
```

| a | b |
|---|---|

<!-- a note -->

Last paragraph.
"""

def kinds(text):
    return [(p["kind"], p["text"]) for p in blocks.parse(text)]

class Parse(unittest.TestCase):
    def test_pieces(self):
        k = kinds(DOC)
        self.assertEqual([x[0] for x in k], ["fixed", "heading", "para", "item", "item", "item", "heading",
                                             "fixed", "fixed", "fixed", "para"])
        self.assertEqual(k[2][1], "Intro paragraph\nover two lines.")
        self.assertEqual(k[4][1], "Second rule,\nwrapped.\n- a nested point")
        self.assertIn("# not a heading", k[7][1])  # code stays one locked piece

    def test_numbered_and_lazy_lines(self):
        k = kinds("1. One\n2. Two\ncontinued\n")
        self.assertEqual(k, [("item", "One"), ("item", "Two\ncontinued")])

def apply(text, *a, **kw):
    out, err = blocks.change(text, *a, **kw)
    assert err is None, err
    return out

class Change(unittest.TestCase):
    def test_changing_one_piece_leaves_the_rest_byte_for_byte(self):
        out = apply(DOC, "change", 3, "First rule.", "The first rule, reworded.")
        self.assertEqual(out, DOC.replace("- First rule.", "- The first rule, reworded."))

    def test_a_multi_line_item_keeps_its_shape(self):
        out = apply(DOC, "change", 4, "Second rule,\nwrapped.\n- a nested point", "Second,\nstill wrapped.\n- a nested point")
        self.assertIn("- Second,\n  still wrapped.\n  - a nested point\n- Third rule.", out)

    def test_typed_markdown_cant_break_the_structure(self):
        out = apply(DOC, "change", 3, "First rule.", "# Not a heading\n---\n- not a new item")
        # (a "- " line inside an item becomes a point under it: still inside the item)
        self.assertIn("- \\# Not a heading\n  \\---\n  - not a new item\n- Second rule,", out)
        self.assertEqual([p["kind"] for p in blocks.parse(out)], [p["kind"] for p in blocks.parse(DOC)])
        para = apply(DOC, "change", 2, "Intro paragraph\nover two lines.", "## sneaky\n- list?\n\n\nfine")
        self.assertIn("\\## sneaky\n\\- list?\nfine\n\n- First rule.", para)
        self.assertEqual(len(blocks.parse(para)), len(blocks.parse(DOC)))

    def test_locked_pieces_and_changes_made_meanwhile_are_refused(self):
        for i in (0, 1, 7, 8, 9):
            self.assertEqual(blocks.change(DOC, "change", i, blocks.parse(DOC)[i]["text"], "x")[1], "That part is kept exactly as it is.")
        out, err = blocks.change(DOC, "change", 3, "What I saw before.", "Mine.")
        self.assertIn("changed while you were editing", err)
        self.assertEqual(out, DOC)
        self.assertIn("Remove", blocks.change(DOC, "change", 3, "First rule.", "  \n")[1])
        self.assertIsNotNone(blocks.change(DOC, "change", 99, "", "x")[1])

    def test_remove(self):
        out = apply(DOC, "remove", 3, "First rule.")
        self.assertEqual(out, DOC.replace("- First rule.\n", ""))
        out = apply(DOC, "remove", 2, "Intro paragraph\nover two lines.")
        self.assertEqual(out, DOC.replace("Intro paragraph\nover two lines.\n\n", ""))
        out = apply(DOC, "remove", 10, "Last paragraph.")
        self.assertTrue(out.endswith("<!-- a note -->\n"))

    def test_add_after_an_item_continues_the_list(self):
        out = apply(DOC, "add", 5, new="Fourth rule.")
        self.assertIn("- Third rule.\n- Fourth rule.\n\n## Code", out)
        self.assertEqual(apply("1. One\n2. Two\n", "add", 1, new="Three"), "1. One\n2. Two\n3. Three\n")

    def test_add_under_a_heading_joins_the_list_that_follows(self):
        text = "## Rules\n\n- Old.\n"
        self.assertEqual(apply(text, "add", 0, new="New first."), "## Rules\n\n- New first.\n- Old.\n")

    def test_add_a_paragraph(self):
        self.assertEqual(apply("# T\n\nOne.\n", "add", 1, new="Two."), "# T\n\nOne.\n\nTwo.\n")
        self.assertEqual(apply("# T\n\nOne.\n", "add", 0, new="Zero.", kind="para"), "# T\n\nZero.\n\nOne.\n")

    def test_add_at_the_top_goes_under_a_header(self):
        out = apply("---\nname: x\n---\nBody.\n", "add", -1, new="First.")
        self.assertEqual(out, "---\nname: x\n---\n\nFirst.\n\nBody.\n")
        self.assertEqual(apply("Body.\n", "add", -1, new="First."), "First.\n\nBody.\n")

    def test_an_empty_document(self):
        self.assertEqual(apply("", "add", -1, new="Hello."), "Hello.\n")
        self.assertEqual(apply("", "add", -1, new="Hello.", kind="item"), "- Hello.\n")


class Renaming(unittest.TestCase):
    def test_a_helper_takes_a_new_name_and_remembers_the_old_one(self):
        with tempfile.TemporaryDirectory() as folder:
            team.save(folder, "agent", "editor", "---\nname: editor\ndescription: Checks the writing carefully.\n---\n\nRead it twice.\n")
            team.save(folder, "agent", "other", "---\nname: other\ndescription: Another helper altogether.\n---\n\nx\n")
            for bad in ("other", "../up", ""):
                with self.assertRaises(ValueError):
                    team.rename_helper(folder, "editor", bad)
            team.rename_helper(folder, "editor", "proofreader")
            self.assertEqual(sorted(x["name"] for x in team.load(folder)["agents"]), ["other", "proofreader"])
            self.assertEqual(team.formerly(folder, "proofreader"), ["editor"])
            self.assertIn("Read it twice.", (Path(folder) / ".claude/agents/proofreader.md").read_text())

if __name__ == "__main__":
    unittest.main()
