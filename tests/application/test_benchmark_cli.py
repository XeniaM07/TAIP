import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from taip.ai_integration.config import ProviderConfig, ProviderKind
from taip.application import benchmark_cli
from taip.application.runtime import build_runtime
from tests.ai_integration.test_providers import RecordingTransport, completion


class BenchmarkCLITests(unittest.TestCase):
    def test_explicit_gemma_case_uses_requested_model_and_two_bounded_calls(self):
        config = ProviderConfig("gemma", ProviderKind.GEMINI, "gemma-4-26b-a4b-it", "synthetic-only")
        wire = RecordingTransport(
            completion(ProviderKind.GEMINI, '{"data":{}}'),
            completion(ProviderKind.GEMINI, '{"assignments":[]}'),
        )
        runtime = build_runtime((config,), transport=wire)
        case_id = benchmark_cli.PILOT_CASES[0].case_id
        output = io.StringIO()
        with (
            patch.object(sys, "argv", ["benchmark", "--case", case_id, "--live", "gemma", "--live", "gemma"]),
            patch("taip.ai_integration.config.load_provider_configs", return_value=(config,)),
            patch("taip.application.runtime.build_runtime", return_value=runtime),
            redirect_stdout(output),
        ):
            self.assertEqual(benchmark_cli.main(), 0)
        models = json.loads(output.getvalue())["models"]
        self.assertEqual(list(models), ["gemma"])
        self.assertEqual(models["gemma"]["api_model_id"], config.api_model_id)
        self.assertEqual([row["case_id"] for row in models["gemma"]["cases"]], [case_id])
        self.assertEqual(len(wire.requests), 2)
        self.assertTrue(all(request["url"].endswith(f"/models/{config.api_model_id}:generateContent") for request in wire.requests))
