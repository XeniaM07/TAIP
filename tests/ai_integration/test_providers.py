"""Offline wire-contract checks for the three real timetable adapters."""

from importlib import import_module, util
from dataclasses import replace
import json
import unittest

from taip.ai_integration.config import ProviderConfig, ProviderKind
from taip.ai_integration.errors import AIConfigurationError, AIResponseError
from taip.common.timetable_contracts import (
    OriginalProblem, TeachingRequirement, TimetableData, TimetableProblemSnapshot,
)
from taip.common.timetable_protocols import AIProviderPort


class RecordingTransport:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []

    def post(self, **request):
        self.requests.append(request)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def completion(kind, text='{"data":{}}', *, finish=None):
    if kind is ProviderKind.GEMINI:
        return {
            "modelVersion": "returned-model-version",
            "candidates": [{"content": {"parts": [{"text": text}]},
                            "finishReason": finish or "STOP"}],
        }
    return {
        "model": "returned-model-version",
        "choices": [{"message": {"content": text}, "finish_reason": finish or "stop"}],
    }


class TimetableProviderTests(unittest.TestCase):
    def setUp(self):
        name = "taip.ai_integration.providers"
        self.assertIsNotNone(util.find_spec(name), "Real timetable provider adapters must exist")
        self.providers = import_module(name)
        self.error = import_module("taip.ai_integration.errors").AIProviderError

    def config(self, kind, **options):
        return ProviderConfig(
            model_id=kind.value, provider=kind, api_model_id="exact-vendor-model",
            api_key="fake-never-print-secret", account_id="0" * 32 if kind is ProviderKind.CLOUDFLARE else None, **options,
        )

    def adapter(self, kind, transport, **options):
        classes = {
            ProviderKind.GEMINI: self.providers.GeminiTimetableAdapter,
            ProviderKind.GROQ: self.providers.GroqTimetableAdapter,
            ProviderKind.OPENAI: self.providers.OpenAITimetableAdapter,
            ProviderKind.CLOUDFLARE: self.providers.CloudflareTimetableAdapter,
        }
        return classes[kind](self.config(kind, **options), transport)

    def snapshot(self, kind):
        return TimetableProblemSnapshot(
            "snapshot-local", "draft-local", "problem-local", kind.value, 2,
            "Text vechi care nu mai este autoritar", TimetableData(),
        )

    def assert_error(self, kind, envelope, code):
        transport = RecordingTransport(envelope)
        with self.assertRaises(self.error) as caught:
            self.adapter(kind, transport).extract(OriginalProblem("problem-local", "Clasa a IX-a"))
        self.assertEqual(caught.exception.code, code)
        self.assertEqual(len(transport.requests), 1)
        self.assertNotIn("fake-never-print-secret", str(caught.exception))
        return caught.exception

    def test_three_adapters_implement_canonical_port_and_trust_local_identity(self):
        for kind in ProviderKind:
            with self.subTest(provider=kind):
                transport = RecordingTransport(completion(kind))
                adapter = self.adapter(kind, transport)
                self.assertIsInstance(adapter, AIProviderPort)
                result = adapter.extract(OriginalProblem("problem-local", "Clasa a IX-a are matematică."))
                self.assertEqual(result.problem_id, "problem-local")
                self.assertEqual(result.model_id, kind.value)
                self.assertEqual(result.data, TimetableData())
                self.assertEqual(result.raw_response, '{"data":{}}')
                self.assertEqual(adapter.config, self.config(kind))
                with self.assertRaises(AttributeError):
                    adapter.model_id = "changed"

    def test_gemini_request_uses_header_auth_and_current_response_format(self):
        transport = RecordingTransport(completion(ProviderKind.GEMINI))
        adapter = self.adapter(ProviderKind.GEMINI, transport, timeout_seconds=12, max_output_tokens=2048,
                               temperature=0.25, max_response_bytes=4096)
        adapter.extract(OriginalProblem("problem-local", "Elevi români: \"IX A\"\n"))
        request = transport.requests[0]
        self.assertEqual(request["url"], "https://generativelanguage.googleapis.com/v1beta/models/exact-vendor-model:generateContent")
        self.assertNotIn("fake-never-print-secret", request["url"])
        self.assertEqual(request["headers"]["x-goog-api-key"], "fake-never-print-secret")
        self.assertEqual(request["headers"]["Content-Type"], "application/json")
        self.assertEqual(request["timeout_seconds"], 12)
        self.assertEqual(request["max_response_bytes"], 4096)
        body = request["body"]
        generation = body["generationConfig"]
        self.assertEqual(generation["responseFormat"], {"text": {"mimeType": "APPLICATION_JSON"}})
        self.assertEqual(generation["maxOutputTokens"], 2048)
        self.assertEqual(generation["temperature"], 0.25)
        self.assertNotIn("responseMimeType", generation)
        self.assertIn("JSON", body["systemInstruction"]["parts"][0]["text"])
        self.assertEqual(json.loads(body["contents"][0]["parts"][0]["text"]), {"prompt": "Elevi români: \"IX A\"\n"})

    def test_gemini_flash_reserves_more_reasoning_for_solving_within_the_same_ceiling(self):
        kind = ProviderKind.GEMINI
        config = ProviderConfig("gemini", kind, "gemini-3.6-flash", "test-only", max_output_tokens=4096,
                                use_json_schema=True)
        transport = RecordingTransport(completion(kind), completion(kind, '{"assignments":[]}'))
        records = []
        adapter = self.providers.GeminiTimetableAdapter(config, transport, observer=records.append)
        adapter.extract(OriginalProblem("sample", "Nine lessons."))
        adapter.solve(self.snapshot(kind))
        for request, level, invocation in zip(transport.requests, ("MINIMAL", "LOW"), records, strict=True):
            body = request["body"]
            controls = body["generationConfig"]
            self.assertEqual(controls["thinkingConfig"], {"thinkingLevel": level})
            self.assertEqual(controls["maxOutputTokens"], 4096)
            self.assertIn("schema", controls["responseFormat"]["text"])
            self.assertNotIn("temperature", controls)
            self.assertIsNone(invocation.generation_parameters.temperature)

    def test_gemma_supports_inline_and_explicit_native_json_with_minimal_thinking(self):
        from taip.ai_integration.response_schema import solution_json_schema

        kind = ProviderKind.GEMINI
        for native in (True, False):
            with self.subTest(native=native):
                config = ProviderConfig("gemma", kind, "gemma-4-26b-a4b-it", "test-only", use_json_schema=native)
                transport = RecordingTransport(completion(kind, '{"assignments":[]}'))
                provider = self.providers.GeminiTimetableAdapter(config, transport)
                provider.solve(replace(self.snapshot(kind), model_id="gemma"))
                body = transport.requests[0]["body"]
                controls = body["generationConfig"]
                self.assertEqual(controls["thinkingConfig"], {"thinkingLevel": "MINIMAL"})
                self.assertEqual(controls["responseMimeType"], "application/json")
                self.assertEqual(controls["temperature"], 0.0)
                self.assertNotIn("responseFormat", controls)
                if native:
                    self.assertEqual(controls["responseJsonSchema"], solution_json_schema())
                else:
                    self.assertNotIn("responseJsonSchema", controls)
                    self.assertIn("Output JSON Schema:", body["systemInstruction"]["parts"][0]["text"])

    def test_chat_requests_pin_model_and_completion_budget_at_the_direct_endpoints(self):
        for kind, url in (
            (ProviderKind.GROQ, "https://api.groq.com/openai/v1/chat/completions"),
            (ProviderKind.OPENAI, "https://api.openai.com/v1/chat/completions"),
        ):
            with self.subTest(provider=kind):
                transport = RecordingTransport(completion(kind))
                self.adapter(kind, transport).extract(OriginalProblem("p", "Date"))
                request = transport.requests[0]
                self.assertEqual(request["url"], url)
                self.assertEqual(request["headers"]["Authorization"], "Bearer fake-never-print-secret")
                body = request["body"]
                self.assertEqual(body["model"], "exact-vendor-model")
                self.assertIs(body["stream"], False)
                self.assertEqual(body["max_completion_tokens"], 8192)
                self.assertEqual(body["response_format"], {"type": "json_object"})
                self.assertEqual([message["role"] for message in body["messages"]], ["system", "user"])
                for unwanted in ("provider", "models", "tools", "plugins", "max_tokens"):
                    self.assertNotIn(unwanted, body)
                if kind is ProviderKind.OPENAI:
                    self.assertNotIn("reasoning_effort", body)
                    self.assertEqual(body["service_tier"], "default")
                    self.assertIs(body["store"], False)
                    self.assertNotIn("temperature", body)
                else:
                    self.assertEqual(body["temperature"], 0)
                    self.assertNotIn("reasoning_effort", body)

    def test_openai_default_model_disables_reasoning(self):
        config = ProviderConfig("openai", ProviderKind.OPENAI, "gpt-6-luna", "synthetic-key")
        transport = RecordingTransport(completion(ProviderKind.OPENAI))
        self.providers.OpenAITimetableAdapter(config, transport).extract(OriginalProblem("p", "One class."))
        self.assertEqual(transport.requests[0]["body"]["reasoning_effort"], "none")

    def test_groq_gpt_oss_keeps_the_output_budget_available_for_final_json(self):
        from taip.ai_integration.config import load_provider_configs
        from taip.ai_integration.response_schema import solution_json_schema
        from tests.ai_integration.test_config import provider_environment

        kind = ProviderKind.GROQ
        for model in ("openai/gpt-oss-120b", "openai/gpt-oss-20b", "another-model"):
            with self.subTest(model=model):
                _, config, _ = load_provider_configs(provider_environment() | {"GROQ_MODEL": model})
                transport = RecordingTransport(completion(kind, '{"assignments":[]}'))
                self.providers.GroqTimetableAdapter(config, transport).solve(self.snapshot(kind))
                body = transport.requests[0]["body"]
                if model == "another-model":
                    self.assertNotIn("reasoning_effort", body)
                    self.assertNotIn("include_reasoning", body)
                    self.assertEqual(body["response_format"], {"type": "json_object"})
                else:
                    self.assertEqual(body["reasoning_effort"], "low")
                    self.assertIs(body["include_reasoning"], False)
                    self.assertNotIn("reasoning_format", body)
                    self.assertEqual(body["response_format"]["type"], "json_schema")
                    self.assertIs(body["response_format"]["json_schema"]["strict"], True)
                    self.assertEqual(body["response_format"]["json_schema"]["schema"], solution_json_schema())

    def test_cloudflare_extraction_distinguishes_weekly_demand_from_slot_availability(self):
        problem = OriginalProblem("source", "Class Alba needs one Music lesson each week. Lin teaches it. "
                                  "The only available period is Tuesday at 10:00. No additional rules.")
        for native in (True, False):
            with self.subTest(native=native):
                kind = ProviderKind.CLOUDFLARE
                wire = RecordingTransport(completion(kind))
                self.adapter(kind, wire, use_json_schema=native, max_output_tokens=4096).extract(problem)
                request, = wire.requests
                body = request["body"]
                system, user = body["messages"]
                self.assertEqual(json.loads(user["content"]), {"prompt": problem.prompt})
                guidance = system["content"]
                self.assertIn("one requirements entry linking class_id, subject_id and teacher_id", guidance)
                self.assertIn("sessions_per_week: one lesson per week is 1", guidance)
                self.assertIn("Put each available school period in time_slots", guidance)
                self.assertIn("Never mark an available period unavailable", guidance)
                self.assertIn("return an empty constraints array", guidance)
                self.assertNotIn("Alba", guidance)
                self.assertEqual(body["max_tokens"], 4096)
                if native:
                    self.assertNotIn("Output JSON Schema:", guidance)
                else:
                    self.assertEqual(json.loads(guidance.rsplit("\n", 1)[1])["type"], "object")

    def test_cloudflare_native_solve_requires_the_confirmed_lesson_count(self):
        from taip.ai_integration.response_schema import solution_json_schema

        kind = ProviderKind.CLOUDFLARE
        for counts, total in (((3, 2, 2, 2), 9), ((), 0)):
            with self.subTest(counts=counts):
                requirements = tuple(TeachingRequirement(f"r{i}", "c", "s", "t", n) for i, n in enumerate(counts))
                snapshot = replace(self.snapshot(kind), data=TimetableData(requirements=requirements))
                wire = RecordingTransport(completion(kind, '{"assignments":[]}'))
                adapter = self.adapter(kind, wire, use_json_schema=True, max_output_tokens=4096)
                candidate = adapter.solve(snapshot)
                request, = wire.requests
                body = request["body"]
                self.assertEqual(body["max_tokens"], 4096)
                schema = body["response_format"]["json_schema"]
                assignments = schema["properties"]["assignments"]
                self.assertEqual((assignments["minItems"], assignments["maxItems"]), (total, total))
                self.assertIn(f"Return exactly {total} assignments", body["messages"][0]["content"])
                self.assertEqual(candidate.assignments, ())
                self.assertNotIn("minItems", solution_json_schema()["properties"]["assignments"])

    def test_cloudflare_route_uses_secret_once_and_settles_against_the_account(self):
        from taip.ai_integration.config import load_provider_configs
        from taip.ai_integration.factory import AIProviderFactory
        from tests.ai_integration.test_config import provider_environment

        account = "ab" * 16
        env = provider_environment() | {"CLOUDFLARE_API_TOKEN": "private-test-token", "CLOUDFLARE_ACCOUNT_ID": account}
        kind = ProviderKind.CLOUDFLARE
        response = completion(kind)
        response["usage"] = {"prompt_tokens": 110, "completion_tokens": 20, "total_tokens": 130}
        transport = RecordingTransport(response)
        factory = AIProviderFactory(load_provider_configs(env), transport=transport)
        self.assertEqual(factory.MODEL_IDS, ("gemini", "groq", "llama"))
        self.assertEqual(factory.model_catalog()[-1]["label"], "Llama 3.3 70B · Cloudflare")
        self.assertEqual(transport.requests, [])
        self.assertEqual(factory.get_provider("llama").extract(OriginalProblem("p", "One class.")).model_id, "llama")
        request, = transport.requests
        self.assertEqual(request["url"], f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/v1/chat/completions")
        self.assertEqual(request["headers"]["Authorization"], "Bearer private-test-token")
        self.assertEqual(set(request["body"]), {"model", "max_tokens", "messages", "stream", "temperature", "response_format"})
        self.assertEqual(request["body"]["max_tokens"], 4096)
        self.assertFalse(request["body"]["stream"])
        self.assertEqual(factory.quota_status("llama").tokens_in_minute, 130)
        self.assertEqual(factory.quota_status("gemini").requests_in_day, 0)
        self.assertEqual(factory.quota_status("groq").requests_in_day, 0)
        self.assertNotIn(account, repr(factory.model_catalog()))
        self.assertNotIn("private-test-token", repr(request["body"]))

    def test_gemma_uses_the_google_credential_shared_quota_and_bounded_completion(self):
        from taip.ai_integration.config import load_provider_configs
        from taip.ai_integration.factory import AIProviderFactory
        from tests.ai_integration.test_config import provider_environment

        for configured, expected in ((8192, 4096), (2048, 2048)):
            with self.subTest(max_output_tokens=configured):
                environment = provider_environment() | {"TAIP_AI_MAX_OUTPUT_TOKENS": str(configured)}
                transport = RecordingTransport(completion(ProviderKind.GEMINI))
                factory = AIProviderFactory(load_provider_configs(environment), transport=transport)
                result = factory.get_provider("gemma").extract(OriginalProblem("p", "One class."))
                self.assertEqual(result.model_id, "gemma")
                request = transport.requests[0]
                self.assertEqual(request["url"], "https://generativelanguage.googleapis.com/v1beta/models/gemma-4-26b-a4b-it:generateContent")
                self.assertEqual(request["headers"]["x-goog-api-key"], "fake-gemini-secret")
                self.assertEqual(request["body"]["generationConfig"]["maxOutputTokens"], expected)
                self.assertEqual(factory.quota_status("gemini"), factory.quota_status("gemma"))
                self.assertEqual(factory.quota_status("gemma").requests_in_day, 1)
                self.assertEqual(factory.quota_status("groq").requests_in_day, 0)
                self.assertNotIn("qwen", factory.MODEL_IDS)

    def test_qwen_solve_budget_tracks_assignments_and_ids_within_the_free_output_limit(self):
        from taip.ai_integration.rate_limits import RateLimiter
        from taip.ai_integration.request_guard import measure_request
        from taip.common.timetable_contracts import Room, TeachingRequirement, TimeSlot, Weekday

        class MeasuringLimiter(RateLimiter):
            def __init__(self):
                super().__init__()
                self.estimates = []

            def acquire(self, key, **options):
                self.estimates.append(options["estimated_tokens"])
                return super().acquire(key, **options)

        kind = ProviderKind.GROQ
        config = ProviderConfig("qwen", kind, "qwen/qwen3.8-27b", "local-key", max_output_tokens=4096,
                                use_json_schema=True)
        complex_data = TimetableData(
            rooms=(Room("bio-lab", "Biology Lab"),),
            time_slots=tuple(TimeSlot(f"slot-{i}", Weekday.MONDAY, i + 1) for i in range(9)),
            requirements=tuple(TeachingRequirement(f"req-bio-{i}", f"c{i}", "biology", f"t{i}", 3)
                               for i in range(6)),
        )
        small_data = replace(complex_data, requirements=complex_data.requirements[:1])
        medium_data = replace(complex_data, requirements=complex_data.requirements[:3])
        long_ids = replace(medium_data, rooms=(Room("ș" * 100, "Biology Lab"),))
        shapes = (complex_data, small_data, medium_data, long_ids)
        transport = RecordingTransport(*(completion(kind, '{"assignments":[]}') for _ in shapes))
        records, limiter = [], MeasuringLimiter()
        adapter = self.providers.GroqTimetableAdapter(config, transport, observer=records.append, limiter=limiter)
        for data in shapes:
            adapter.solve(replace(self.snapshot(kind), data=data, model_id="qwen"))
        for request, invocation, estimated in zip(transport.requests, records, limiter.estimates, strict=True):
            body = request["body"]
            budget = body["max_completion_tokens"]
            self.assertEqual(body["reasoning_effort"], "none")
            self.assertNotIn("reasoning_format", body)
            self.assertEqual(invocation.generation_parameters.max_output_tokens, budget)
            self.assertEqual(estimated, measure_request(body, max_bytes=config.max_request_bytes) + budget + 128)
        complex_body, small_body, medium_body, long_body = [request["body"] for request in transport.requests]
        self.assertEqual(complex_body["max_completion_tokens"], 1000)
        self.assertEqual(small_body["max_completion_tokens"], 512)
        self.assertTrue(512 < medium_body["max_completion_tokens"] < 1000)
        self.assertEqual(long_body["max_completion_tokens"], 1000)

        bounded = RecordingTransport(completion(kind, '{"assignments":[]}', finish="length"))
        adapter = self.providers.GroqTimetableAdapter(replace(config, max_output_tokens=300), bounded)
        with self.assertRaises(self.error) as caught:
            adapter.solve(replace(self.snapshot(kind), data=long_ids, model_id="qwen"))
        self.assertEqual(caught.exception.code, "output_truncated")
        self.assertEqual(len(bounded.requests), 1)
        self.assertEqual(bounded.requests[0]["body"]["max_completion_tokens"], 300)

    def test_schema_mode_is_explicit_and_never_silently_downgraded(self):
        from taip.ai_integration.response_schema import extraction_json_schema, groq_response_schema
        for kind in ProviderKind:
            with self.subTest(provider=kind):
                transport = RecordingTransport(completion(kind))
                self.adapter(kind, transport, use_json_schema=True).extract(OriginalProblem("p", "Date"))
                body = transport.requests[0]["body"]
                self.assertNotIn("Output JSON Schema:", json.dumps(body))
                if kind is ProviderKind.GEMINI:
                    self.assertEqual(body["generationConfig"]["responseFormat"]["text"]["schema"], extraction_json_schema())
                elif kind is ProviderKind.CLOUDFLARE:
                    self.assertEqual(body["response_format"], {"type": "json_schema", "json_schema": extraction_json_schema()})
                else:
                    shape = body["response_format"]
                    self.assertEqual(shape["type"], "json_schema")
                    self.assertIs(shape["json_schema"]["strict"], True)
                    expected = extraction_json_schema()
                    if kind is ProviderKind.GROQ:
                        expected = groq_response_schema(expected)
                    self.assertEqual(shape["json_schema"]["schema"], expected)

    def test_gemini_solving_sends_the_schema_once_in_each_mode(self):
        from taip.ai_integration.response_schema import solution_json_schema

        for native_schema in (False, True):
            with self.subTest(native_schema=native_schema):
                kind = ProviderKind.GEMINI
                transport = RecordingTransport(completion(kind, '{"assignments":[]}'))
                self.adapter(kind, transport, use_json_schema=native_schema).solve(self.snapshot(kind))
                body = transport.requests[0]["body"]
                system = body["systemInstruction"]["parts"][0]["text"]
                self.assertIn("confirmed hard constraints", system)
                output_format = body["generationConfig"]["responseFormat"]["text"]
                if native_schema:
                    self.assertEqual(output_format["schema"], solution_json_schema())
                    self.assertNotIn("Output JSON Schema:", system)
                else:
                    self.assertNotIn("schema", output_format)
                    self.assertEqual(json.loads(system.rsplit("\n", 1)[1]), solution_json_schema())

    def test_solve_sends_confirmed_data_and_keeps_invalid_assignments(self):
        raw = '{"assignments":[{"requirement_id":"unknown","occurrence":-1,"slot_id":"unknown","room_id":"unknown"}]}'
        for kind in ProviderKind:
            with self.subTest(provider=kind):
                transport = RecordingTransport(completion(kind, raw))
                result = self.adapter(kind, transport).solve(self.snapshot(kind))
                self.assertEqual(result.snapshot_id, "snapshot-local")
                self.assertEqual(result.model_id, kind.value)
                self.assertEqual(result.assignments[0].occurrence, -1)
                self.assertEqual(result.assignments[0].requirement_id, "unknown")
                body = transport.requests[0]["body"]
                serialized = json.dumps(body, ensure_ascii=False)
                self.assertNotIn("Text vechi", serialized)
                if kind is ProviderKind.GEMINI:
                    user = body["contents"][0]["parts"][0]["text"]
                else:
                    user = body["messages"][1]["content"]
                self.assertEqual(set(json.loads(user)), {"data"})

    def test_foreign_snapshot_is_rejected_before_network(self):
        for kind in ProviderKind:
            transport = RecordingTransport()
            wrong = ProviderKind.GROQ if kind is ProviderKind.GEMINI else ProviderKind.GEMINI
            with self.assertRaises(AIResponseError) as caught:
                self.adapter(kind, transport).solve(self.snapshot(wrong))
            self.assertEqual(caught.exception.code, "model_mismatch")
            self.assertEqual(transport.requests, [])

    def test_provider_mismatch_is_rejected_at_construction(self):
        with self.assertRaises(AIConfigurationError):
            self.providers.GeminiTimetableAdapter(self.config(ProviderKind.GROQ), RecordingTransport())

    def test_gemini_joins_final_text_parts_and_excludes_thoughts(self):
        envelope = completion(ProviderKind.GEMINI)
        envelope["candidates"][0]["content"]["parts"] = [
            {"thought": True, "text": "private reasoning"},
            {"text": '{"data":'}, {"text": '{}}'},
        ]
        result = self.adapter(ProviderKind.GEMINI, RecordingTransport(envelope)).extract(OriginalProblem("p", "Date"))
        self.assertEqual(result.raw_response, '{"data":{}}')

    def test_truncated_responses_are_rejected_even_when_text_is_valid_json(self):
        for kind in ProviderKind:
            reasons = ("MAX_TOKENS", "CONTINUATION") if kind is ProviderKind.GEMINI else ("length",)
            for reason in reasons:
                self.assert_error(kind, completion(kind, finish=reason), "output_truncated")

    def test_blocked_or_refused_outputs_are_reported_without_body_disclosure(self):
        for kind in ProviderKind:
            finish = "SAFETY" if kind is ProviderKind.GEMINI else "content_filter"
            self.assert_error(kind, completion(kind, finish=finish), "provider_refusal")
        self.assert_error(ProviderKind.GEMINI, {"promptFeedback": {"blockReason": "SAFETY"}}, "provider_refusal")
        for kind in (ProviderKind.GROQ, ProviderKind.OPENAI):
            envelope = completion(kind)
            envelope["choices"][0]["message"]["refusal"] = "private refusal message"
            error = self.assert_error(kind, envelope, "provider_refusal")
            self.assertNotIn("private refusal", str(error))

    def test_http_200_error_envelopes_and_choice_errors_are_not_successes(self):
        for kind in ProviderKind:
            error = self.assert_error(kind, {"error": {"code": 429, "message": "private upstream text"}}, "rate_limit")
            self.assertNotIn("private upstream", str(error))
        envelope = completion(ProviderKind.OPENAI, finish="error")
        envelope["choices"][0]["error"] = {"code": 503, "message": "private"}
        self.assert_error(ProviderKind.OPENAI, envelope, "provider_unavailable")

    def test_malformed_missing_or_multiple_candidates_are_rejected(self):
        for kind in ProviderKind:
            valid = completion(kind)
            key = "candidates" if kind is ProviderKind.GEMINI else "choices"
            for candidates in (None, [], "wrong", [None], valid[key] * 2):
                self.assert_error(kind, {key: candidates}, "invalid_envelope")
            unknown = completion(kind, finish="NEW_UNRECOGNIZED_REASON")
            self.assert_error(kind, unknown, "invalid_envelope")

    def test_empty_nontext_and_tool_outputs_are_rejected(self):
        self.assert_error(ProviderKind.GEMINI, {
            "candidates": [{"finishReason": "STOP", "content": {"parts": [{"functionCall": {"name": "x"}}]}}],
        }, "invalid_envelope")
        for kind in (ProviderKind.GROQ, ProviderKind.OPENAI):
            for content in (None, [], {}, "", "   "):
                envelope = completion(kind, content)
                self.assert_error(kind, envelope, "invalid_envelope")
            self.assert_error(kind, completion(kind, finish="tool_calls"), "invalid_envelope")

    def test_model_json_is_decoded_strictly_without_retry_or_repair(self):
        for kind in ProviderKind:
            transport = RecordingTransport(completion(kind, '```json\n{"data":{}}\n```'))
            with self.assertRaises(AIResponseError) as caught:
                self.adapter(kind, transport).extract(OriginalProblem("p", "Date"))
            self.assertEqual(caught.exception.code, "invalid_json")
            self.assertEqual(len(transport.requests), 1)

    def test_transport_failure_is_propagated_unchanged_without_fallback(self):
        for kind in ProviderKind:
            failure = self.error("timeout")
            transport = RecordingTransport(failure)
            with self.assertRaises(self.error) as caught:
                self.adapter(kind, transport).extract(OriginalProblem("p", "Date"))
            self.assertIs(caught.exception, failure)
            self.assertEqual(len(transport.requests), 1)


if __name__ == "__main__":
    unittest.main()
