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
    def test_explicit_qwen_case_uses_requested_model_and_two_bounded_calls(self):
        config = ProviderConfig("qwen", ProviderKind.GROQ, "qwen/qwen3.8-27b", "synthetic-only")
        wire = RecordingTransport(
            completion(ProviderKind.GROQ, '{"data":{}}'),
            completion(ProviderKind.GROQ, '{"assignments":[]}'),
        )
        runtime = build_runtime((config,), transport=wire)
        case_id = benchmark_cli.PILOT_CASES[0].case_id
        output = io.StringIO()
        with (
            patch.object(sys, "argv", ["benchmark", "--case", case_id, "--live", "qwen", "--live", "qwen"]),
            patch("taip.ai_integration.config.load_provider_configs", return_value=(config,)),
            patch("taip.application.runtime.build_runtime", return_value=runtime),
            redirect_stdout(output),
        ):
            self.assertEqual(benchmark_cli.main(), 0)
        models = json.loads(output.getvalue())["models"]
        self.assertEqual(list(models), ["qwen"])
        self.assertEqual(models["qwen"]["api_model_id"], config.api_model_id)
        self.assertEqual([row["case_id"] for row in models["qwen"]["cases"]], [case_id])
        self.assertEqual([request["body"]["model"] for request in wire.requests], [config.api_model_id] * 2)
