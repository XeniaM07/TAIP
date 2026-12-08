import io
import json
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from taip.ai_integration.config import CLOUDFLARE_LLAMA_MODEL, ProviderConfig, ProviderKind
from taip.application import benchmark_cli
from taip.application.runtime import build_runtime
from tests.ai_integration.test_providers import RecordingTransport, completion


class BenchmarkCLITests(unittest.TestCase):
    def test_explicit_gemma_case_uses_requested_model_and_two_bounded_calls(self):
        config = ProviderConfig("gemma", ProviderKind.GEMINI, "gemma-4-26b-a4b-it", "synthetic-only")
        self.check_case(config, f"/models/{config.api_model_id}:generateContent")

    def test_explicit_llama_case_uses_requested_model_and_two_bounded_calls(self):
        config = ProviderConfig("llama", ProviderKind.CLOUDFLARE, CLOUDFLARE_LLAMA_MODEL, "synthetic-only", account_id="a" * 32)
        self.check_case(config, f"/accounts/{config.account_id}/ai/v1/chat/completions")

    def check_case(self, config, url_suffix):
        wire = RecordingTransport(
            completion(config.provider, '{"data":{}}'),
            completion(config.provider, '{"assignments":[]}'),
        )
        runtime = build_runtime((config,), transport=wire)
        case_id = benchmark_cli.PILOT_CASES[0].case_id
        output = io.StringIO()
        with (
            patch.object(sys, "argv", ["benchmark", "--case", case_id, "--live", config.model_id, "--live", config.model_id]),
            patch("taip.ai_integration.config.load_provider_configs", return_value=(config,)),
            patch("taip.application.runtime.build_runtime", return_value=runtime),
            redirect_stdout(output),
        ):
            self.assertEqual(benchmark_cli.main(), 0)
        models = json.loads(output.getvalue())["models"]
        self.assertEqual(list(models), [config.model_id])
        self.assertEqual(models[config.model_id]["api_model_id"], config.api_model_id)
        self.assertEqual([row["case_id"] for row in models[config.model_id]["cases"]], [case_id])
        self.assertEqual(len(wire.requests), 2)
        self.assertTrue(all(request["url"].endswith(url_suffix) for request in wire.requests))

    def test_unconfigured_selection_reports_current_roster_before_any_call(self):
        config = ProviderConfig("gemma", ProviderKind.GEMINI, "gemma-4-26b-a4b-it", "synthetic-only")
        wire = RecordingTransport()
        runtime = build_runtime((config,), transport=wire)
        error = io.StringIO()
        with (
            patch.object(sys, "argv", ["benchmark", "--live", "gemma", "--live", "llama"]),
            patch("taip.ai_integration.config.load_provider_configs", return_value=(config,)),
            patch("taip.application.runtime.build_runtime", return_value=runtime),
            redirect_stderr(error),
            self.assertRaises(SystemExit) as stopped,
        ):
            benchmark_cli.main()
        self.assertEqual(stopped.exception.code, 2)
        self.assertIn("Unconfigured live model(s): llama. Configured: gemma.", error.getvalue())
        self.assertEqual(wire.requests, [])
