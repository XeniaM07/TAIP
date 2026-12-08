"""Real adapters through Redis admission, protected gateway and workflow HTTP."""

from collections import Counter
import json
from types import SimpleNamespace
from threading import Lock
import unittest

import fakeredis
import httpx

from taip.ai_integration.config import ProviderKind, load_provider_configs
from taip.ai_integration.http_transport import HTTPJSONTransport
from taip.application.runtime import build_runtime
from taip.deployment.core import create_core_app
from taip.deployment.gateway import create_gateway_app
from taip.deployment.redis_limits import RedisRateLimiter
from tests.ai_integration.test_mock_provider import EXTRACTION_RESPONSE, SOLUTION_RESPONSE, PROMPT
from tests.ai_integration.test_providers import completion
from tests.deployment.test_gateway import TOKEN, settings


class ProtectedAIOrchestrationTests(unittest.IsolatedAsyncioTestCase):
    async def setup_stack(self, *, limited=None, workers_ai=False):
        counts, lock = Counter(), Lock()
        def provider_wire(request):
            if request.url.host == "generativelanguage.googleapis.com":
                self.assertEqual(request.headers["x-goog-api-key"], "synthetic-private-gemini")
                kind = ProviderKind.GEMINI
                workspace = {
                    "/v1beta/models/exact-gemini:generateContent": "gemini",
                    "/v1beta/models/exact-gemma:generateContent": "gemma",
                }[request.url.path]
            elif request.url.host == "api.cloudflare.com":
                self.assertEqual(request.headers["Authorization"], "Bearer synthetic-private-workers")
                self.assertEqual(request.url.path, "/client/v4/accounts/" + "a" * 32 + "/ai/v1/chat/completions")
                kind, workspace = ProviderKind.CLOUDFLARE, "llama"
            else:
                self.assertEqual(request.url.host, "api.groq.com")
                self.assertEqual(request.headers["Authorization"], "Bearer synthetic-private-groq")
                kind, workspace = ProviderKind.GROQ, "groq"
            with lock:
                counts[workspace] += 1
                count = counts[workspace]
            if limited == workspace and count == 2:
                return httpx.Response(429, headers={"Retry-After": "2"})
            if count == 1:
                output = EXTRACTION_RESPONSE
            elif workspace == "llama":
                body = json.loads(request.content)
                offered = json.loads(body["messages"][-1]["content"])["legal_patterns"]
                self.assertEqual(offered, {"S1": ["L1"], "S2": ["L1"]})
                schema = body["response_format"]["json_schema"]
                self.assertEqual(set(schema["required"]), set(offered))
                for slot, options in offered.items():
                    self.assertEqual(schema["properties"][slot], {"type": "string", "enum": options})
                output = '{"S1":"L1","S2":"L1"}'
            else:
                output = SOLUTION_RESPONSE
            return httpx.Response(200, json=completion(kind, output))
        redis = fakeredis.FakeRedis()
        self.addCleanup(redis.close)
        transport = HTTPJSONTransport(transport=httpx.MockTransport(provider_wire))
        self.addCleanup(transport.close)
        provider_gate = RedisRateLimiter(redis, namespace="taip:test:providers")
        environment = {
            "GEMINI_MODEL": "exact-gemini", "GROQ_MODEL": "exact-groq", "GEMMA_MODEL": "exact-gemma",
            "GEMINI_API_KEY": "synthetic-private-gemini", "GROQ_API_KEY": "synthetic-private-groq",
        }
        if workers_ai:
            environment.update(CLOUDFLARE_ACCOUNT_ID="a" * 32, CLOUDFLARE_API_TOKEN="synthetic-private-workers")
        configs = load_provider_configs(environment)
        runtime = build_runtime(configs, transport=transport, limiter=provider_gate)
        self.addCleanup(runtime.close)
        core = create_core_app(runtime.workflow, settings(), redis_client=redis,
                               owner=SimpleNamespace(is_current=lambda: True, close=lambda: None))
        core_wire = httpx.ASGITransport(app=core)
        async def upstream(request):
            if request.url.host == "core":
                return await core_wire.handle_async_request(request)
            return httpx.Response(200, text="static frontend")
        gate = RedisRateLimiter(redis, namespace="taip:test:http")
        gateway = create_gateway_app(settings(), limiter=gate, transport=httpx.MockTransport(upstream))
        self.addAsyncCleanup(gateway.aclose)
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=gateway), base_url="https://public.test",
                                   headers={"Authorization": "Bearer " + TOKEN})
        self.addAsyncCleanup(client.aclose)
        return client, runtime, counts, gate

    async def test_full_protected_three_provider_flow_has_six_generations_and_cached_replays(self):
        client, runtime, counts, gate = await self.setup_stack()
        catalog = (await client.get("/api/runtime")).json()
        self.assertEqual(catalog["mode"], "live")
        self.assertEqual([row["model_id"] for row in catalog["models"]], ["gemini", "groq", "gemma"])
        self.assertNotIn("synthetic-private", str(catalog))
        created = await client.post("/api/sessions", json={"prompt": PROMPT})
        self.assertEqual(created.status_code, 201, created.text)
        prefix = "/api/sessions/" + created.json()["session_id"]
        extracted = await client.post(prefix + "/extract")
        self.assertEqual(extracted.status_code, 200, extracted.text)
        for model in ("gemini", "groq", "gemma"):
            for action in ("confirm", "solve", "verify", "confirm", "solve", "verify"):
                response = await client.post(prefix + "/models/" + model + "/" + action + "?session_view=true")
                self.assertEqual(response.status_code, 200, response.text)
            workspace = response.json()["models"][model]
            self.assertEqual(workspace["verification"]["status"], "verified")
            self.assertEqual(len(workspace["attempts"]), 2)
            self.assertTrue(all("raw_response" not in attempt for attempt in workspace["attempts"]))
        self.assertEqual((await client.post(prefix + "/extract")).status_code, 200)
        self.assertEqual(sum(counts.values()), 6)
        comparison = await client.get(prefix + "/compare")
        self.assertEqual(len(comparison.json()["models"]), 3)
        for model, requests in (("gemini", 4), ("groq", 2), ("gemma", 4)):
            self.assertEqual(runtime.workflow.providers.quota_status(model).requests_in_day, requests)
        self.assertEqual(gate.snapshot("global-http-admission").in_flight, 0)

    async def test_workers_ai_profile_runs_llama_as_an_independent_third_workspace(self):
        client, runtime, counts, _ = await self.setup_stack(workers_ai=True)
        catalog = (await client.get("/api/runtime")).json()
        self.assertEqual([row["model_id"] for row in catalog["models"]], ["gemini", "groq", "llama"])
        session = (await client.post("/api/sessions", json={"prompt": PROMPT})).json()
        prefix = "/api/sessions/" + session["session_id"]
        response = await client.post(prefix + "/extract", json={"model_ids": ["llama"]})
        self.assertEqual(response.status_code, 200, response.text)
        for action in ("confirm", "solve", "verify"):
            response = await client.post(prefix + "/models/llama/" + action + "?session_view=true")
            self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["models"]["llama"]["verification"]["status"], "verified")
        self.assertEqual(counts, {"llama": 2})
        self.assertEqual(runtime.workflow.providers.quota_status("llama").requests_in_day, 2)
        self.assertEqual(runtime.workflow.providers.quota_status("gemini").requests_in_day, 0)

    async def test_provider_rate_limit_survives_all_http_layers_without_an_automatic_retry(self):
        client, runtime, counts, gate = await self.setup_stack(limited="groq")
        session = (await client.post("/api/sessions", json={"prompt": PROMPT})).json()
        prefix = "/api/sessions/" + session["session_id"]
        await client.post(prefix + "/extract")
        await client.post(prefix + "/models/groq/confirm?session_view=true")
        response = await client.post(prefix + "/models/groq/solve?session_view=true")
        self.assertEqual(response.status_code, 200, response.text)
        workspace = response.json()["models"]["groq"]
        self.assertEqual(workspace["status"], "FAILED")
        self.assertEqual(workspace["failure"]["code"], "rate_limit")
        self.assertEqual(workspace["failure"]["retry_after_seconds"], 2)
        self.assertTrue(workspace["failure"]["retryable"])
        self.assertIsNotNone(workspace["snapshot"])
        self.assertEqual(counts["groq"], 2)
        self.assertEqual(gate.snapshot("global-http-admission").in_flight, 0)
