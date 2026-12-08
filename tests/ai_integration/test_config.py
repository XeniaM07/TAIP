"""Controlled configuration checks; no real environment or credentials are read."""

from collections.abc import Mapping
from dataclasses import FrozenInstanceError
from importlib import import_module, util
import os
import sys
import unittest
from unittest.mock import patch


def provider_environment():
    return {
        "GEMINI_API_KEY": "fake-gemini-secret",
        "GEMINI_MODEL": "gemini/vendor-model-v1",
        "GROQ_API_KEY": "fake-groq-secret",
        "GROQ_MODEL": "vendor/exact-model:free",
        "GEMMA_MODEL": "gemma-4-26b-a4b-it",
    }


class UnreadableEnvironment(Mapping):
    def __getitem__(self, key):
        raise AssertionError("Import must not inspect the environment")

    def __iter__(self):
        raise AssertionError("Import must not inspect the environment")

    def __len__(self):
        raise AssertionError("Import must not inspect the environment")


class ProviderConfigurationTests(unittest.TestCase):
    def setUp(self):
        name = "taip.ai_integration.config"
        self.assertIsNotNone(util.find_spec(name), "The provider configuration module must exist")
        self.config = import_module(name)
        self.error = import_module("taip.ai_integration.errors").AIConfigurationError

    def make_config(self, **changes):
        values = {
            "model_id": "gemini",
            "provider": self.config.ProviderKind.GEMINI,
            "api_model_id": "vendor/exact-model:free",
            "api_key": "fake-never-print-this-secret",
        }
        values.update(changes)
        return self.config.ProviderConfig(**values)

    def test_provider_configuration_preserves_identity_and_safe_defaults(self):
        config = self.make_config()
        self.assertEqual(config.model_id, "gemini")
        self.assertEqual(config.provider.value, "gemini")
        self.assertEqual(config.api_model_id, "vendor/exact-model:free")
        self.assertEqual(config.api_key, "fake-never-print-this-secret")
        self.assertEqual(config.timeout_seconds, 60.0)
        self.assertEqual(config.max_output_tokens, 8192)
        self.assertEqual(config.temperature, 0.0)
        self.assertEqual(config.max_response_bytes, 1048576)
        self.assertIs(config.use_json_schema, False)
        self.assertEqual(self.config.ProviderKind.GROQ.value, "groq")
        self.assertEqual(self.config.ProviderKind.OPENAI.value, "openai")

    def test_config_is_immutable_and_has_no_instance_dictionary(self):
        config = self.make_config()
        with self.assertRaises(FrozenInstanceError):
            config.api_model_id = "another-model"
        self.assertFalse(hasattr(config, "__dict__"))

    def test_api_key_is_excluded_from_repr_and_error_messages(self):
        secret = "fake-never-print-this-secret"
        self.assertNotIn(secret, repr(self.make_config(api_key=secret)))
        with self.assertRaises(self.error) as caught:
            self.make_config(api_key=" " + secret)
        error = caught.exception
        self.assertIsInstance(error, ValueError)
        self.assertEqual(error.code, "configuration_error")
        self.assertEqual(error.field, "api_key")
        self.assertNotIn(secret, str(error))
        self.assertNotIn(secret, repr(error))
        self.assertNotIn(secret, repr(vars(error)))

    def test_strings_require_nonempty_trimmed_values_without_coercion(self):
        for field in ("model_id", "api_model_id", "api_key"):
            for value in ("", " ", "\t", " leading", "trailing ", None, 42, True):
                with self.subTest(field=field, value=value):
                    with self.assertRaises(self.error) as caught:
                        self.make_config(**{field: value})
                    self.assertEqual(caught.exception.field, field)

    def test_provider_requires_provider_kind_instead_of_string_or_other_values(self):
        for value in ("gemini", "unknown", None, True, 1):
            with self.subTest(value=value):
                with self.assertRaises(self.error) as caught:
                    self.make_config(provider=value)
                self.assertEqual(caught.exception.field, "provider")

    def test_timeout_requires_positive_finite_number_and_rejects_boolean(self):
        for value in (0, -1, float("nan"), float("inf"), -float("inf"), True, False, "60", None):
            with self.subTest(value=value):
                with self.assertRaises(self.error) as caught:
                    self.make_config(timeout_seconds=value)
                self.assertEqual(caught.exception.field, "timeout_seconds")
        self.assertEqual(self.make_config(timeout_seconds=1).timeout_seconds, 1)
        self.assertEqual(self.make_config(timeout_seconds=0.01).timeout_seconds, 0.01)

    def test_temperature_accepts_endpoints_and_rejects_nonfinite_or_outside_bounds(self):
        for value in (-0.01, 2.01, float("nan"), float("inf"), -float("inf"), True, "0", None):
            with self.subTest(value=value):
                with self.assertRaises(self.error) as caught:
                    self.make_config(temperature=value)
                self.assertEqual(caught.exception.field, "temperature")
        self.assertEqual(self.make_config(temperature=0).temperature, 0)
        self.assertEqual(self.make_config(temperature=2).temperature, 2)

    def test_limits_require_positive_integers_without_lossy_coercion(self):
        for field in ("max_output_tokens", "max_response_bytes"):
            for value in (0, -1, 1.0, 1.5, True, False, "8192", None):
                with self.subTest(field=field, value=value):
                    with self.assertRaises(self.error) as caught:
                        self.make_config(**{field: value})
                    self.assertEqual(caught.exception.field, field)
            self.assertEqual(getattr(self.make_config(**{field: 1}), field), 1)

    def test_schema_flag_requires_exact_boolean(self):
        for value in (0, 1, "true", "false", None):
            with self.subTest(value=value):
                with self.assertRaises(self.error) as caught:
                    self.make_config(use_json_schema=value)
                self.assertEqual(caught.exception.field, "use_json_schema")
        self.assertIs(self.make_config(use_json_schema=True).use_json_schema, True)

    def test_loader_requires_every_provider_and_preserves_exact_vendor_model_slugs(self):
        environment = provider_environment()
        before = dict(environment)
        configs = self.config.load_provider_configs(environment)
        self.assertIsInstance(configs, tuple)
        self.assertEqual(tuple(config.model_id for config in configs), ("gemini", "groq", "gemma"))
        self.assertEqual(tuple(config.provider for config in configs), (
            self.config.ProviderKind.GEMINI,
            self.config.ProviderKind.GROQ,
            self.config.ProviderKind.GEMINI,
        ))
        self.assertEqual(tuple(config.api_model_id for config in configs), (
            "gemini/vendor-model-v1", "vendor/exact-model:free", "gemma-4-26b-a4b-it",
        ))
        self.assertEqual(tuple(config.api_key for config in configs), (
            "fake-gemini-secret", "fake-groq-secret", "fake-gemini-secret",
        ))
        self.assertEqual(tuple(config.use_json_schema for config in configs), (False, False, False))
        self.assertEqual(environment, before)

    def test_cloudflare_credentials_select_an_independent_bounded_llama_slot(self):
        env = provider_environment() | {
            "CLOUDFLARE_API_TOKEN": "private-cloudflare-token", "CLOUDFLARE_ACCOUNT_ID": "ab" * 16,
            "LLAMA_REQUESTS_PER_DAY": "90", "GEMMA_REQUESTS_PER_DAY": "80", "QWEN_REQUESTS_PER_DAY": "70",
            "LLAMA_MAX_CONCURRENT": "1", "GEMMA_TOKENS_PER_MINUTE": "4000", "OPENAI_REQUESTS_PER_MINUTE": "3",
        }
        del env["GEMMA_MODEL"]
        gemini, groq, llama = self.config.load_provider_configs(env)
        self.assertEqual((gemini.model_id, groq.model_id, llama.model_id), ("gemini", "groq", "llama"))
        self.assertEqual(llama.provider, self.config.ProviderKind.CLOUDFLARE)
        self.assertEqual(llama.api_model_id, "@cf/meta/llama-3.3-70b-instruct-fp8-fast")
        self.assertTrue(llama.use_json_schema)
        self.assertEqual(llama.max_output_tokens, 4096)
        self.assertEqual(llama.rate_limits.requests_per_day, 70)
        self.assertEqual(llama.rate_limits.max_concurrent, 1)
        self.assertEqual(llama.rate_limits.tokens_per_minute, 4000)
        self.assertEqual(llama.rate_limits.requests_per_minute, 3)
        self.assertNotIn(llama.account_id, repr(llama))
        self.assertNotIn(llama.api_key, repr(llama))
        self.assertNotEqual(self.config.provider_quota_key(gemini), self.config.provider_quota_key(llama))
        rotated = self.config.load_provider_configs(env | {
            "CLOUDFLARE_API_TOKEN": "replacement", "TAIP_AI_MAX_OUTPUT_TOKENS": "768", "LLAMA_JSON_SCHEMA": "false",
        })[-1]
        self.assertEqual(rotated.max_output_tokens, 768)
        self.assertFalse(rotated.use_json_schema)
        self.assertEqual(self.config.provider_quota_key(llama), self.config.provider_quota_key(rotated))

    def test_partial_cloudflare_identity_or_malformed_account_fails_safely(self):
        token = {"CLOUDFLARE_API_TOKEN": "private-cloudflare-token"}
        for settings, expected in (
            (token, "CLOUDFLARE_ACCOUNT_ID"),
            ({"CLOUDFLARE_ACCOUNT_ID": "0" * 32}, "CLOUDFLARE_API_TOKEN"),
            (token | {"CLOUDFLARE_ACCOUNT_ID": "AB" * 16}, "CLOUDFLARE_ACCOUNT_ID"),
            (token | {"CLOUDFLARE_ACCOUNT_ID": "0" * 31 + "/"}, "CLOUDFLARE_ACCOUNT_ID"),
            (token | {"CLOUDFLARE_ACCOUNT_ID": "a" * 33}, "CLOUDFLARE_ACCOUNT_ID"),
            (token | {"CLOUDFLARE_ACCOUNT_ID": "0" * 32, "CLOUDFLARE_API_TOKEN_FILE": "path"},
             "CLOUDFLARE_API_TOKEN_FILE"),
        ):
            with self.subTest(field=expected), self.assertRaises(self.error) as caught:
                self.config.load_provider_configs(provider_environment() | settings)
            self.assertEqual(caught.exception.field, expected)
            self.assertNotIn(token["CLOUDFLARE_API_TOKEN"], str(caught.exception))

    def test_loader_reports_missing_or_invalid_required_variables_safely(self):
        for field in provider_environment():
            for value in (None, "", " ", " untrimmed ", True, 42):
                with self.subTest(field=field, value=value):
                    environment = provider_environment()
                    if value is None:
                        del environment[field]
                    else:
                        environment[field] = value
                    with self.assertRaises(self.error) as caught:
                        self.config.load_provider_configs(environment)
                    self.assertEqual(caught.exception.field, field)
                    for secret in ("fake-gemini-secret", "fake-groq-secret", "fake-openai-secret"):
                        self.assertNotIn(secret, str(caught.exception))
                        self.assertNotIn(secret, repr(caught.exception))
        with self.assertRaises(self.error):
            self.config.load_provider_configs({})

    def test_loader_applies_shared_controls_and_independent_schema_flags(self):
        environment = provider_environment() | {
            "TAIP_AI_TIMEOUT_SECONDS": "12.5",
            "TAIP_AI_MAX_OUTPUT_TOKENS": "2048",
            "TAIP_AI_TEMPERATURE": "0.25",
            "TAIP_AI_MAX_RESPONSE_BYTES": "4096",
            "GEMINI_JSON_SCHEMA": "true",
            "GROQ_JSON_SCHEMA": "false",
            "GEMMA_JSON_SCHEMA": "true",
            "UNRELATED_PROVIDER_API_KEY": "ignored-fake-secret",
        }
        before = dict(environment)
        configs = self.config.load_provider_configs(environment)
        for config in configs:
            self.assertEqual(config.timeout_seconds, 12.5)
            self.assertEqual(config.max_output_tokens, 2048)
            self.assertEqual(config.temperature, 0.25)
            self.assertEqual(config.max_response_bytes, 4096)
        self.assertEqual(tuple(config.use_json_schema for config in configs), (True, False, True))
        self.assertEqual(environment, before)

    def test_loader_rejects_invalid_numeric_controls_without_exposing_values(self):
        invalid = {
            "TAIP_AI_TIMEOUT_SECONDS": ("", "0", "-1", "nan", "inf", "-inf", "true", "fake-secret"),
            "TAIP_AI_MAX_OUTPUT_TOKENS": ("", "0", "-1", "1.5", "true", "nan", "fake-secret"),
            "TAIP_AI_TEMPERATURE": ("", "-0.1", "2.1", "nan", "inf", "true", "fake-secret"),
            "TAIP_AI_MAX_RESPONSE_BYTES": ("", "0", "-1", "1.5", "true", "inf", "fake-secret"),
        }
        for field, values in invalid.items():
            for value in values:
                with self.subTest(field=field, value=value):
                    with self.assertRaises(self.error) as caught:
                        self.config.load_provider_configs(provider_environment() | {field: value})
                    self.assertEqual(caught.exception.field, field)
                    self.assertNotIn("fake-secret", str(caught.exception))
                    self.assertIsNone(caught.exception.__cause__)

    def test_model_specific_schema_defaults_allow_explicit_overrides(self):
        google_settings = provider_environment() | {"GEMINI_MODEL": self.config.GEMINI_FLASH_MODEL}
        gemini, _, gemma = self.config.load_provider_configs(google_settings)
        self.assertTrue(gemini.use_json_schema)
        self.assertFalse(gemma.use_json_schema)
        gemini, _, gemma = self.config.load_provider_configs(google_settings | {
            "GEMINI_JSON_SCHEMA": "false", "GEMMA_JSON_SCHEMA": "true",
        })
        self.assertFalse(gemini.use_json_schema)
        self.assertTrue(gemma.use_json_schema)
        for groq_model in ("openai/gpt-oss-20b", "openai/gpt-oss-120b"):
            with self.subTest(groq_model=groq_model):
                environment = provider_environment() | {"GROQ_MODEL": groq_model}
                gemini, groq, gemma = self.config.load_provider_configs(environment)
                self.assertFalse(gemini.use_json_schema)
                self.assertTrue(groq.use_json_schema)
                self.assertFalse(gemma.use_json_schema)
                _, groq, gemma = self.config.load_provider_configs(environment | {
                    "GROQ_JSON_SCHEMA": "false", "GEMMA_JSON_SCHEMA": "false",
                })
                self.assertFalse(groq.use_json_schema)
                self.assertFalse(gemma.use_json_schema)

    def test_loader_schema_flags_accept_only_lowercase_true_or_false(self):
        for field in ("GEMINI_JSON_SCHEMA", "GROQ_JSON_SCHEMA", "GEMMA_JSON_SCHEMA"):
            for value in ("TRUE", "False", " true", "false ", "1", "0", "", True, False):
                with self.subTest(field=field, value=value):
                    with self.assertRaises(self.error) as caught:
                        self.config.load_provider_configs(provider_environment() | {field: value})
                    self.assertEqual(caught.exception.field, field)

    def test_loader_reads_environment_at_call_time_and_does_not_merge_explicit_mapping(self):
        with patch.object(os, "environ", provider_environment()):
            first = self.config.load_provider_configs()
        with patch.object(os, "environ", provider_environment() | {"GEMINI_MODEL": "changed-at-call-time"}):
            second = self.config.load_provider_configs()
            with self.assertRaises(self.error):
                self.config.load_provider_configs({})
        self.assertEqual(first[0].api_model_id, "gemini/vendor-model-v1")
        self.assertEqual(second[0].api_model_id, "changed-at-call-time")

    def test_google_models_share_a_budget_and_old_service_caps_survive_migration(self):
        old_controls = {
            "OPENROUTER_REQUESTS_PER_MINUTE": "2", "OPENROUTER_REQUESTS_PER_DAY": "10",
            "OPENROUTER_TOKENS_PER_MINUTE": "4000", "OPENROUTER_MAX_CONCURRENT": "1",
            "OPENROUTER_WARNING_FRACTION": "0.5",
        }
        env = provider_environment() | old_controls | {
            "OPENAI_REQUESTS_PER_DAY": "4", "GROQ_REQUESTS_PER_MINUTE": "1", "QWEN_TOKENS_PER_MINUTE": "3500",
        }
        gemini, groq, gemma = self.config.load_provider_configs(env)
        self.assertEqual(groq.rate_limits, self.config.RateLimitPolicy(1, 4, 3500, 1, 0.5))
        self.assertEqual(gemma.rate_limits, self.config.RateLimitPolicy(2, 4, 3500, 1, 0.5))
        self.assertEqual(gemini.rate_limits, gemma.rate_limits)
        self.assertEqual(self.config.provider_quota_key(gemini), self.config.provider_quota_key(gemma))
        self.assertNotEqual(self.config.provider_quota_key(groq), self.config.provider_quota_key(gemma))
        with self.assertRaises(self.error) as caught:
            self.config.load_provider_configs(provider_environment() | {"OPENROUTER_TOKENS_PER_MINUTE": "0"})
        self.assertEqual(caught.exception.field, "OPENROUTER_TOKENS_PER_MINUTE")

    def test_looser_quota_needs_both_slots_and_retains_legacy_override_precedence(self):
        for settings, expected in (
            ({"OPENAI_REQUESTS_PER_DAY": "500"}, 100),
            ({"GROQ_REQUESTS_PER_DAY": "500"}, 100),
            ({"GROQ_REQUESTS_PER_DAY": "500", "OPENAI_REQUESTS_PER_DAY": "400",
              "OPENROUTER_REQUESTS_PER_DAY": "2"}, 400),
            ({"GROQ_REQUESTS_PER_DAY": "500", "QWEN_REQUESTS_PER_DAY": "300",
              "OPENAI_REQUESTS_PER_DAY": "400"}, 300),
        ):
            with self.subTest(settings=settings):
                gemini, groq, gemma = self.config.load_provider_configs(provider_environment() | settings)
                self.assertEqual(groq.rate_limits.requests_per_day, expected)
                self.assertEqual(gemma.rate_limits, gemini.rate_limits)

    def test_legacy_secrets_and_model_do_not_substitute_for_groq_credentials_or_gemma_model(self):
        env = provider_environment() | {
            "OPENAI_API_KEY": "old-openai", "OPENROUTER_API_KEY": "old-router",
            "OPENAI_MODEL": "old-model", "OPENROUTER_MODEL": "old-router-model",
        }
        for field in ("GROQ_API_KEY", "GEMMA_MODEL"):
            with self.assertRaises(self.error) as caught:
                self.config.load_provider_configs({key: value for key, value in env.items() if key != field})
            self.assertEqual(caught.exception.field, field)

    def test_explicit_gemma_limit_does_not_change_the_groq_budget(self):
        gemini, groq, gemma = self.config.load_provider_configs(provider_environment() | {
            "GEMMA_REQUESTS_PER_DAY": "12", "QWEN_REQUESTS_PER_DAY": "33", "GEMINI_REQUESTS_PER_DAY": "20",
        })
        self.assertEqual(gemini.rate_limits.requests_per_day, 12)
        self.assertEqual(gemma.rate_limits, gemini.rate_limits)
        self.assertEqual(groq.rate_limits.requests_per_day, 33)

    def test_gemma_slot_cannot_duplicate_the_other_google_model(self):
        with self.assertRaises(self.error) as caught:
            self.config.load_provider_configs(provider_environment() | {"GEMINI_MODEL": "gemma-4-26b-a4b-it"})
        self.assertEqual(caught.exception.field, "GEMMA_MODEL")

    def test_import_does_not_read_environment(self):
        name = "taip.ai_integration._config_import_test"
        spec = util.spec_from_file_location(name, self.config.__file__)
        module = util.module_from_spec(spec)
        with patch.dict(sys.modules, {name: module}):
            with patch.object(os, "environ", UnreadableEnvironment()):
                spec.loader.exec_module(module)


if __name__ == "__main__":
    unittest.main()
