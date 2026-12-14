"""The ndl web app serves its page, its sample and ndl's viewer."""
import unittest

from fastapi.testclient import TestClient

from server.app import make_app


class App(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(make_app(None))

    def test_the_page_and_its_scripts_are_served(self):
        page = self.client.get("/")
        self.assertEqual(page.status_code, 200)
        for script in ("/api/ndlviewer.js", "/sample.js"):
            self.assertIn(script, page.text)
        self.assertIn("NDLViewer", self.client.get("/api/ndlviewer.js").text)
        self.assertIn("NDLViewer.create", self.client.get("/sample.js").text)

    def test_health(self):
        self.assertEqual(self.client.get("/api/health").json()["app"], "ndl")


if __name__ == "__main__":
    unittest.main()
