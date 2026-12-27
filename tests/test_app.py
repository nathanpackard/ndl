"""The ndl web app serves its page, its sample, ndl's viewer and the assistant."""
import json
import re
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from server.app import make_app
from server.assistant import API, editable, make_assistant


class App(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(make_app())

    def test_the_page_and_its_scripts_are_served(self):
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        for script in ("/api/ndlviewer.js", "/api/sample.js"):
            self.assertIn(script, page.text)
        self.assertIn("NDLViewer", self.client.get("/api/ndlviewer.js").text)
        self.assertIn("window.ndlSample", self.client.get("/api/sample.js").text)

    def test_health(self):
        self.assertEqual(self.client.get("/api/health").json()["app"], "ndl")

    def test_the_assistant_answers(self):
        reply = self.client.get("/api/assistant")
        self.assertEqual(reply.status_code, 200)
        self.assertEqual(reply.json()["name"], "Assistant")


class Packages(unittest.TestCase):
    def test_web_packages_are_exact_versions(self):
        package = json.loads((Path(__file__).parents[1] / "web" / "package.json").read_text())
        for name, version in {**package["dependencies"], **package["devDependencies"]}.items():
            self.assertRegex(version, r"^\d+\.\d+\.\d+$", name)


class AssistantLimits(unittest.TestCase):
    def test_hidden_files_are_never_edited(self):
        self.assertTrue(editable("notes/today.md"))
        for rel in (".claude/settings.json", ".git/config", "a/.assistant/conversations/x.json"):
            self.assertFalse(editable(rel))

    def test_edits_only_in_an_open_folder(self):
        self.assertFalse(make_assistant(None).policy.editable("notes.md", "chat"))
        folder = Path(tempfile.mkdtemp())
        assistant = make_assistant(folder)
        self.assertTrue(assistant.policy.editable("notes.md", "chat"))
        self.assertEqual(assistant.workdir(), folder)

    def test_it_can_read_the_headers_its_prompt_names(self):
        assistant = make_assistant(None)
        headers = assistant.workdir() / "ndl"
        named = set(re.findall(r"(?:image|imageIO|processing)(?:/\w+)?\.h\b", API))
        self.assertIn("processing/morphology.h", named)
        for rel in named:
            self.assertTrue((headers / rel).is_file(), rel)
        self.assertIn("void gaussian_blur", (headers / "processing" / "convolution.h").read_text())
        self.assertIn(API, assistant.prompt(None))

    def test_the_prompt_says_how_to_make_a_picture_3d(self):
        for folder in (None, Path(tempfile.mkdtemp())):
            told = make_assistant(folder).prompt(None)
            self.assertIn("propose make-3d (method model: a real 3D object from the picture, it guesses the hidden", told)
            self.assertIn("sides; method relief: the depth map as a volume, one side only). depth-image: a grey picture of distance.", told)
            self.assertIn("channels are not depth: a picture of shape (h, w, 3) is flat.", told)

    def test_nothing_is_added_to_an_open_folder(self):
        folder = Path(tempfile.mkdtemp())
        assistant = make_assistant(folder)
        self.assertEqual(list(folder.iterdir()), [])
        self.assertNotIn(API, assistant.prompt(None))

    def test_settings_are_the_toolkits_place_in_the_folder(self):
        folder = Path(tempfile.mkdtemp())
        self.assertEqual(make_assistant(folder).settings.file(), folder / ".assistant" / "settings.json")

    def test_the_page_reaches_media_only_through_the_typed_client(self):
        root = Path(__file__).resolve().parent.parent / "web" / "src"
        for page in root.glob("*.ts*"):
            if ".test." not in page.name:
                self.assertNotRegex(page.read_text(), r"fetch\(\s*[`\"']/api/media", page.name)

    def test_a_request_for_a_picture_is_met_with_the_exact_proposal_not_a_file_or_a_helper(self):
        from server.assistant import NO_FOLDER
        prompt = make_assistant(None).prompt(None)
        self.assertIn(NO_FOLDER, prompt)
        self.assertIn('{"do": "make-picture", "words": ', prompt)   # the block to write, with an example
        self.assertIn("don't hand it to a helper", prompt)
        self.assertIn("no Write", prompt)

    def test_the_runtime_assistant_is_offered_no_tool_that_writes(self):
        assistant = make_assistant(None)
        names = {t["name"] for t in assistant.offered_tools()}
        self.assertIn("Read", names)
        self.assertFalse(names & {"Edit", "Write", "MultiEdit", "NotebookEdit"}, names)
        self.assertTrue({"Edit", "Write"} <= set(assistant.disallowed))

    def test_code_is_proposed_as_an_action_never_left_in_prose(self):
        from server import assistant, engine
        prompt = make_assistant(None).prompt(None)
        for words in ("ALWAYS proposed as an action block", "no ndl.load", "no image names or paths in code",
                      "`volume` (the image on screen) and `reference`", "Never invent a name", "REPLACES the image on screen", "runs the program AT ONCE"):
            self.assertIn(words, prompt)
        # the examples in the prompt are real action blocks and the programs in them run
        import numpy as np
        for example in (assistant.EXAMPLE_TWO, assistant.EXAMPLE_NEW):
            self.assertIn(json.dumps(example), prompt)   # inside an ```action block, as JSON
        rgb = np.random.default_rng(0).integers(0, 255, (16, 20, 3)).astype(np.uint8)
        for second in (np.ones((3, 3), np.uint8), np.ones((3, 3, 3), np.uint8), None):
            scope = {"np": np, "volume": rgb, "reference": second}
            exec(assistant.EXAMPLE_TWO, scope)
            self.assertEqual(scope["result"].shape, rgb.shape)
        scope = {"np": np, "volume": rgb, "reference": None}
        exec(assistant.EXAMPLE_NEW, scope)
        self.assertEqual(scope["result"].dtype, np.uint8)
        # the functions it may use are the module's own, and all of them are listed
        names = assistant.function_names()
        if engine.ndl is None:
            self.assertEqual(names, [])
        else:
            self.assertTrue(names)
            for name in names:
                self.assertTrue(hasattr(engine.ndl, name), name)
                self.assertIn(f"ndl.{name}(", prompt)
            self.assertNotIn("ndl.load(", prompt.replace("no ndl.load", ""))
            self.assertIn("ndl has no others", prompt)

    def test_python_in_prose_is_sent_back_to_be_proposed(self):
        from server.assistant import code_in_prose
        said = lambda text: {"events": [{"type": "text", "text": text}]}
        fenced = "Here:\n```python\nresult = volume\n```"
        self.assertIn("nothing to Apply", code_in_prose(None, said(fenced)).again)
        self.assertIsNone(code_in_prose(None, said(fenced + '\n```action\n{"do": "python", "code": "result = volume"}\n```')))
        self.assertIsNone(code_in_prose(None, said("```cpp\nndl::convolve(a, b);\n```")))
        self.assertIs(make_assistant(None).after_turn, code_in_prose)

    def test_the_runtime_assistant_has_no_helpers_or_skills(self):
        assistant = make_assistant(None)
        self.assertNotIn("team", assistant.features)
        for tool in ("Agent", "Task", "Skill"):
            self.assertNotIn(tool, assistant.policy.allowed_tools)

    def test_the_helper_is_for_looking_up_headers_not_for_the_apps_operations(self):
        from server.toolkits.ai_assistant import team
        crew = team.load(Path(tempfile.mkdtemp()), Path(__file__).resolve().parent.parent / "team")
        explainer = next(a for a in crew["agents"] if a["name"] == "explainer")
        self.assertIn("never use it for", explainer["description"])
        self.assertIn("making pictures", explainer["description"])

    def test_no_web_access(self):
        allowed = make_assistant(None).policy.allowed_tools
        self.assertNotIn("WebSearch", allowed)
        self.assertNotIn("WebFetch", allowed)


if __name__ == "__main__":
    unittest.main()


# the program a model proposed for "convolve the images" that failed on Apply: caught before it runs
BAD_PROGRAM = """import numpy as np
import ndl
a = volume.astype(np.float64)
k = reference.astype(np.float64)
out = ndl.convolved(a, k, border='clamp')
smooth = ndl.gaussian_blur(out, sigma, border='mirror')
stacked = np.stack([out, k])
"""


class CodeChecks(unittest.TestCase):
    NAMES = ["convolve", "gaussian_blur", "box_blur"]

    def check(self, code, **kw):
        from server import codecheck
        return codecheck.check(code, self.NAMES, **kw)

    def test_the_failing_program_is_caught_in_plain_words(self):
        problems = "\n".join(self.check(BAD_PROGRAM))
        self.assertIn("`sigma` isn't defined", problems)
        self.assertIn("ndl.convolved does not exist: did you mean ndl.convolve?", problems)
        self.assertIn("border='mirror' isn't one of the real border modes: clamp, wrap, reflect", problems)
        self.assertIn("never assigns `result`", problems)
        self.assertNotIn("import numpy", problems)  # harmless imports are fine
        self.assertNotIn("import ndl", problems)

    def test_a_good_program_has_no_problems(self):
        good = "import numpy as np\nfrom ndl import convolve\nk = np.ones((3, 3)) / 9\nresult = ndl.convolve(volume, k, border='clamp') if reference is None else np.zeros(2)\n"
        self.assertEqual(self.check(good), [])
        self.assertEqual(self.check("def f(x, *r):\n    return [y for y in x]\nresult = f(volume)\ntry:\n    pass\nexcept ValueError as e:\n    print(e)"), [])

    def test_other_imports_syntax_and_a_missing_ndl_are_refused_plainly(self):
        self.assertIn("`import scipy` isn't available", self.check("import scipy\nresult = volume")[0])
        self.assertIn("isn't valid Python", self.check("result = (")[0])
        self.assertIn("couldn't be built", self.check("import ndl\nresult = volume", engine=False)[0])

    def test_the_server_offers_the_check(self):
        reply = TestClient(make_app()).post("/api/check-code", json={"code": BAD_PROGRAM})
        self.assertEqual(reply.status_code, 200)
        self.assertTrue(reply.json()["problems"])
        self.assertEqual(TestClient(make_app()).post("/api/check-code", json={"code": "result = volume"}).json(), {"problems": []})

    def test_a_reply_with_a_bad_program_goes_back_to_the_model_before_the_person_sees_it(self):
        from server.assistant import block, code_in_prose
        said = lambda text: {"events": [{"type": "text", "text": text}]}
        verdict = code_in_prose(None, said("Here:\n" + block("convolve", BAD_PROGRAM)))
        self.assertIn("would fail", verdict.again)
        self.assertIn("`sigma` isn't defined", verdict.again)
        self.assertIn("don't import them", verdict.again)
        self.assertIsNone(code_in_prose(None, said(block("copy", "result = volume"))))

    def test_the_prompt_says_not_to_import_and_not_to_name_the_reference(self):
        prompt = make_assistant(None).prompt(None)
        for words in ("do not write `import numpy` or `import ndl`", "Don't say in your words which image `reference` is", "\"second\""):
            self.assertIn(words, prompt)

    def test_the_examples_pass_their_own_check(self):
        from server import assistant, codecheck
        for example in (assistant.EXAMPLE_TWO, assistant.EXAMPLE_NEW):
            self.assertEqual(codecheck.check(example, assistant.function_names(), True), [])


class EmptyAndColour(unittest.TestCase):
    def test_a_result_with_an_empty_axis_is_refused_in_plain_words(self):
        import numpy as np
        from server.runner import as_array
        with self.assertRaises(ValueError) as e:
            as_array(np.zeros((0, 8, 3)))
        self.assertIn("result is empty", str(e.exception))
        self.assertEqual(as_array(np.zeros((2, 2))).shape, (2, 2))

    def test_the_assistant_is_told_colour_is_fine_for_3d_and_how_to_make_grey(self):
        from server.assistant import PROMPT as SYSTEM
        self.assertIn("never\nrefuse it or change method because it is colour", SYSTEM)
        self.assertIn("result = a.mean(axis=-1)", SYSTEM)
