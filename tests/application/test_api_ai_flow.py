"""Exercise real provider adapters and routes over an entirely offline HTTP wire."""

import json
from pathlib import Path
from threading import Lock
import unittest

import httpx

from taip.ai_integration.config import CLOUDFLARE_LLAMA_MODEL, load_provider_configs
from taip.ai_integration.http_transport import HTTPJSONTransport
from taip.application.api import create_app
from taip.application.runtime import build_runtime


FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "timetable"
EXTRACTION = json.loads((FIXTURES / "extraction_ai1.json").read_text(encoding="utf8"))
SOLUTION = json.loads((FIXTURES / "valid_solution.json").read_text(encoding="utf8"))
TEST_ACCOUNT = "a" * 32


class ProviderWire:
    def __init__(self, failures=None):
        self.requests = []
        self.failures = failures or {}
        self.lock = Lock()

    def __call__(self, request):
        body = json.loads(request.content)
        google = request.url.host == "generativelanguage.googleapis.com"
        if google:
            kind = "gemma" if "/models/gemma-" in request.url.path else "gemini"
        elif request.url.host == "api.cloudflare.com":
            assert request.url.path == f"/client/v4/accounts/{TEST_ACCOUNT}/ai/v1/chat/completions"
            assert body["model"] == CLOUDFLARE_LLAMA_MODEL
            kind = "llama"
        else:
            assert request.url.host == "api.groq.com"
            assert body["model"] == "openai/gpt-oss-120b"
            kind = "groq"
        user = body["contents"][0]["parts"][0]["text"] if google else body["messages"][-1]["content"]
        operation = "extract" if "prompt" in json.loads(user) else "solve"
        with self.lock:
            self.requests.append((kind, operation))
        failure = self.failures.get((kind, operation))
        if failure == "timeout":
            raise httpx.ReadTimeout("private-transport-details", request=request)
        if failure == "rate_limit":
            return httpx.Response(429, headers={"Retry-After": "12"}, json={"error": "private-upstream-response"})
        if operation == "extract":
            payload = {"data": EXTRACTION["data"], "missing_information": [], "unsupported_requirements": []}
        elif kind == "llama":
            payload = {"S1": "L3/L2", "S2": "L1/L4", "S3": "-/-", "S4": "-/L2", "S5": "-/L3", "S6": "-/-"}
            offered = json.loads(user)["legal_patterns"]
            schema = body["response_format"]["json_schema"]
            assert set(schema["required"]) == set(offered) == set(payload)
            for slot, selected in payload.items():
                assert schema["properties"][slot] == {"type": "string", "enum": offered[slot]}
                assert selected in offered[slot]
        else:
            payload = {"assignments": SOLUTION["assignments"]}
        if failure == "invalid_schema":
            payload = {"assignments": [{"response-private-marker": "never-public"}]}
        text = json.dumps(payload)
        envelope = {
            "modelVersion": "returned-" + kind,
            "candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}],
            "usageMetadata": {"promptTokenCount": 30, "candidatesTokenCount": 10, "totalTokenCount": 40},
        } if google else {
            "model": "returned-" + kind,
            "choices": [{"message": {"content": text}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 30, "completion_tokens": 10, "total_tokens": 40},
        }
        return httpx.Response(200, json=envelope)


class RealProviderApiTests(unittest.IsolatedAsyncioTestCase):
    def runtime(self, wire, model_ids=None, *, cloudflare=False):
        transport = HTTPJSONTransport(transport=httpx.MockTransport(wire))
        self.addCleanup(transport.close)
        env = {
            "GEMINI_MODEL": "test-gemini", "GEMINI_API_KEY": "fake-never-public-gemini",
            "GROQ_MODEL": "openai/gpt-oss-120b", "GROQ_API_KEY": "fake-never-public-groq",
            "GEMMA_MODEL": "gemma-4-26b-a4b-it",
        }
        if cloudflare:
            env.update(CLOUDFLARE_ACCOUNT_ID=TEST_ACCOUNT, CLOUDFLARE_API_TOKEN="fake-never-public-cloudflare")
        configs = load_provider_configs(env)
        if model_ids is not None:
            configs = [config for config in configs if config.model_id in model_ids]
        runtime = build_runtime(configs, transport=transport)
        self.addCleanup(runtime.close)
        return runtime

    def client(self, runtime):
        app = create_app(runtime.workflow, runtime_info=runtime.runtime_info)
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")

    async def test_cloudflare_three_model_flow_makes_six_requests_and_replays_make_zero(self):
        await self.check_three_model_flow("llama")

    async def test_google_three_model_flow_makes_six_requests_and_replays_make_zero(self):
        await self.check_three_model_flow("gemma")

    async def check_three_model_flow(self, third_model):
        wire = ProviderWire()
        runtime = self.runtime(wire, cloudflare=third_model == "llama")
        model_ids = ("gemini", "groq", third_model)
        async with self.client(runtime) as client:
            catalog = (await client.get("/api/runtime")).json()
            self.assertEqual([model["model_id"] for model in catalog["models"]], list(model_ids))
            self.assertEqual(wire.requests, [])
            session_id = (await client.post("/api/sessions", json={"prompt": "Explicit school timetable fixture"})).json()["session_id"]
            extracted = await client.post(f"/api/sessions/{session_id}/extract")
            self.assertEqual(extracted.status_code, 200, extracted.text)
            self.assertEqual(extracted.json()["status"], "DRAFT")
            self.assertEqual(len(wire.requests), 3)
            for model_id in model_ids:
                for action in ("confirm", "solve", "verify"):
                    response = await client.post(f"/api/sessions/{session_id}/models/{model_id}/{action}?session_view=true")
                    self.assertEqual(response.status_code, 200, response.text)
                workspace = response.json()["models"][model_id]
                self.assertEqual(workspace["verification"]["status"], "verified")
                self.assertEqual(len(workspace["attempts"]), 2)
                for attempt in workspace["attempts"]:
                    self.assertNotIn("raw_response", attempt)
                    self.assertNotIn("result", attempt["invocation"])
                    self.assertEqual(attempt["invocation"]["usage"]["total_tokens"], 40)
            self.assertEqual(response.json()["status"], "COMPLETED")
            self.assertCountEqual(wire.requests, [(model, action) for model in model_ids for action in ("extract", "solve")])
            await client.post(f"/api/sessions/{session_id}/extract")
            for model_id in model_ids:
                for action in ("confirm", "solve", "verify"):
                    response = await client.post(f"/api/sessions/{session_id}/models/{model_id}/{action}?session_view=true")
                    self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(len(wire.requests), 6)
            compared = await client.get(f"/api/sessions/{session_id}/compare")
            self.assertEqual({row["model_id"] for row in compared.json()["report"]["rows"]}, set(model_ids))
            catalog = await client.get("/api/runtime")
            self.assertNotIn("fake-never-public", catalog.text)
            self.assertNotIn(TEST_ACCOUNT, catalog.text)
            self.assertNotIn("Explicit school timetable fixture", catalog.text)
            models = {model["model_id"]: model for model in catalog.json()["models"]}
            self.assertEqual(models["groq"]["label"], "GPT-OSS 120B · Groq")
            self.assertEqual(models["groq"]["quota"]["requests_in_day"], 2)
            if third_model == "llama":
                self.assertEqual(models["llama"]["label"], "Llama 3.3 70B · Cloudflare")
                self.assertEqual(models["llama"]["provider"], "cloudflare")
                self.assertEqual(models["llama"]["requested_model_id"], CLOUDFLARE_LLAMA_MODEL)
                self.assertEqual(models["llama"]["quota"]["requests_in_day"], 2)
                self.assertEqual(models["gemini"]["quota"]["requests_in_day"], 2)
            else:
                self.assertEqual(models["gemma"]["label"], "Gemma 4 26B A4B · Google")
                self.assertEqual(models["gemma"]["quota"], models["gemini"]["quota"])
                self.assertEqual(models["gemini"]["quota"]["requests_in_day"], 4)
            self.assertEqual(len(runtime.invocations), 6)

    async def test_partial_provider_failure_is_reconciled_without_automatic_retry(self):
        wire = ProviderWire({("groq", "extract"): "rate_limit"})
        runtime = self.runtime(wire)
        async with self.client(runtime) as client:
            session_id = (await client.post("/api/sessions", json={"prompt": "Explicit fixture"})).json()["session_id"]
            response = await client.post(f"/api/sessions/{session_id}/extract")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["status"], "PARTIAL")
            self.assertEqual(response.json()["models"]["gemma"]["status"], "DRAFT")
            failed = response.json()["models"]["groq"]
            self.assertEqual(failed["status"], "FAILED")
            self.assertEqual(failed["failure"]["retry_after_seconds"], 12)
            self.assertEqual(failed["attempts"][0]["invocation"]["http_status_code"], 429)
            self.assertNotIn("private-upstream-response", response.text)
            self.assertEqual(len(wire.requests), 3)
            catalog = (await client.get("/api/runtime")).json()
            self.assertGreater(catalog["models"][1]["quota"]["cooldown_seconds"], 0)
            self.assertTrue(catalog["models"][1]["warnings"])
            compared = await client.get(f"/api/sessions/{session_id}/compare")
            self.assertEqual(compared.status_code, 200)
            self.assertEqual(len(compared.json()["models"]), 3)

    async def test_timeout_and_invalid_output_return_safe_failed_session_views(self):
        for failure in ("timeout", "invalid_schema"):
            with self.subTest(failure=failure):
                wire = ProviderWire({("gemini", "solve"): failure})
                runtime = self.runtime(wire, ("gemini",))
                async with self.client(runtime) as client:
                    session_id = (await client.post("/api/sessions", json={"prompt": "Explicit fixture"})).json()["session_id"]
                    await client.post(f"/api/sessions/{session_id}/extract")
                    await client.post(f"/api/sessions/{session_id}/models/gemini/confirm")
                    response = await client.post(f"/api/sessions/{session_id}/models/gemini/solve?session_view=true")
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()["status"], "FAILED")
                self.assertEqual(response.json()["models"]["gemini"]["failure"]["code"], failure)
                self.assertEqual(len(wire.requests), 2)
                self.assertNotIn("response-private-marker", response.text)
                self.assertNotIn("private-transport-details", response.text)


if __name__ == "__main__":
    unittest.main()
