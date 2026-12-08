import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from taip.deployment.cloud_run import create_cloud_run_app


class CloudRunTests(unittest.TestCase):
    def test_ui_and_live_api_share_access_control_and_origin(self):
        test_auth = ("taip", "x" * 43)
        with TemporaryDirectory() as directory:
            frontend = Path(directory)
            (frontend / "assets").mkdir()
            (frontend / "index.html").write_text("<h1>TAIP</h1>", encoding="utf-8")
            model_environment = {
                "GEMINI_MODEL": "gemini-test", "GROQ_MODEL": "groq-test", "GEMMA_MODEL": "gemma-test",
                "GEMINI_API_KEY": "fake-gemini-key", "GROQ_API_KEY": "fake-groq-key",
            }
            with patch.dict(os.environ, {
                **model_environment, "TAIP_ACCESS_TOKEN": test_auth[1], "TAIP_FRONTEND_DIR": directory,
            }, clear=True):
                app = create_cloud_run_app()
            with TestClient(app, base_url="https://taip.example") as client:
                self.assertEqual(client.get("/").status_code, 401)
                self.assertEqual(client.get("/api/runtime").status_code, 401)
                self.assertIn("<h1>TAIP</h1>", client.get("/", auth=test_auth).text)
                runtime = client.get("/api/runtime", auth=test_auth).json()
                self.assertEqual(runtime["mode"], "live")
                self.assertEqual([model["model_id"] for model in runtime["models"]], ["gemini", "groq", "gemma"])
                for origin in ({}, {"Origin": "https://other.example"}):
                    response = client.post("/api/sessions", auth=test_auth, headers=origin, json={"prompt": "Orar demo"})
                    self.assertEqual(response.status_code, 403)
                response = client.post("/api/sessions", auth=test_auth, headers={"Origin": "https://taip.example"},
                                       json={"prompt": "Orar demo"})
                self.assertEqual(response.status_code, 201, response.text)
