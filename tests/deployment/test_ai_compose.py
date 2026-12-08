"""Parse live opt-in Compose overlays without an engine or provider calls."""

import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest

from taip.deployment.setup_public import prepare_deployment


REPOSITORY = Path(__file__).resolve().parents[2]
DOCKER = shutil.which("docker")
PROVIDERS = ("GEMINI", "GROQ")
WORKSPACES = (*PROVIDERS, "GEMMA")


@unittest.skipUnless(DOCKER, "Docker CLI is needed to parse Compose")
class LiveAIComposeTests(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        self.public_env = prepare_deployment(self.base / "private deployment")
        docker_config = self.base / "empty docker config"
        docker_config.mkdir()
        # Docker Desktop's bundled plugin discovery depends on the ordinary
        # profile configuration. Supply only its installation directory.
        (docker_config / "config.json").write_text(json.dumps({
            "cliPluginsExtraDirs": [str(Path(DOCKER).parent.parent / "cli-plugins")],
        }), encoding="utf8")
        # Only synthetic test settings enter the child; never inherit vendor
        # credentials, a real .env file, or the user's Docker credential store.
        self.environment = {
            "COMPOSE_DISABLE_ENV_FILE": "1",
            "DOCKER_CONFIG": str(docker_config),
            "USERPROFILE": str(self.base), "HOME": str(self.base),
            "APPDATA": str(self.base), "LOCALAPPDATA": str(self.base),
        }
        self.keys = {}
        for provider in PROVIDERS:
            key = self.base / (provider.lower() + "-fake-key.txt")
            key.write_text("synthetic-never-in-compose-" + provider, encoding="utf8")
            self.keys[provider] = key
            self.environment[provider + "_API_KEY_FILE"] = str(key)
        for workspace in WORKSPACES:
            self.environment[workspace + "_MODEL"] = "vendor/exact-" + workspace.lower()

    def render(self, stack, *, live=True, cloudflare=False, environment=None, extra_env_file=None):
        command = [DOCKER, "compose", "--project-directory", str(REPOSITORY)]
        if stack == "public":
            command.extend(("--env-file", str(self.public_env)))
        else:
            command.extend(("--env-file", str(self.base / "empty.env")))
            (self.base / "empty.env").touch()
        if extra_env_file:
            command.extend(("--env-file", str(extra_env_file)))
        command.extend(("-f", str(REPOSITORY / ("compose.public.yaml" if stack == "public" else "compose.yaml"))))
        if live:
            profile = "cloudflare" if cloudflare else "ai"
            command.extend(("-f", str(REPOSITORY / f"compose.{stack}.{profile}.yaml")))
        command.extend(("config", "--format", "json"))
        return subprocess.run(command, env=dict(self.environment if environment is None else environment),
                              capture_output=True, text=True, check=False, timeout=30)

    def config(self, stack, **options):
        result = self.render(stack, **options)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_public_live_opt_in_preserves_auth_secrets_and_limits_vendor_keys_to_core(self):
        config = self.config("public")
        core = config["services"]["core"]
        gateway = config["services"]["gateway"]
        self.assertEqual(core["environment"]["TAIP_LIVE_AI"], "true")
        expected_auth = {"access_token_hash", "internal_token", "redis_password"}
        self.assertEqual({item["source"] for item in core["secrets"]}, expected_auth | {provider.lower() + "_api_key" for provider in PROVIDERS})
        self.assertEqual({item["source"] for item in gateway["secrets"]}, expected_auth)
        self.assertFalse(any(name.startswith(WORKSPACES) for name in gateway["environment"]))
        self.assertNotIn("secrets", config["services"]["web"])
        self.assertNotIn("ports", core)
        for workspace in WORKSPACES:
            self.assertEqual(core["environment"][workspace + "_MODEL"], "vendor/exact-" + workspace.lower())
            self.assertIsNone(core["environment"].get(workspace + "_JSON_SCHEMA"))
        for provider in PROVIDERS:
            with self.subTest(provider=provider):
                self.assertEqual(core["environment"][provider + "_API_KEY_FILE"], "/run/secrets/" + provider.lower() + "_api_key")
                self.assertNotIn(provider + "_API_KEY", core["environment"])
                self.assertEqual(Path(config["secrets"][provider.lower() + "_api_key"]["file"]), self.keys[provider])
                self.assertNotIn("synthetic-never-in-compose-" + provider, json.dumps(config))

    def test_local_live_opt_in_keeps_loopback_and_mounts_only_file_credentials(self):
        environment = {**self.environment, "GROQ_JSON_SCHEMA": "true", "GEMINI_JSON_SCHEMA": "false", "GEMMA_JSON_SCHEMA": "false"}
        config = self.config("local", environment=environment)
        api = config["services"]["api"]
        self.assertEqual(api["environment"]["TAIP_LIVE_AI"], "true")
        self.assertEqual(api["environment"]["GROQ_JSON_SCHEMA"], "true")
        self.assertEqual(api["environment"]["GEMINI_JSON_SCHEMA"], "false")
        self.assertEqual(api["environment"]["GEMMA_JSON_SCHEMA"], "false")
        self.assertEqual(api["ports"][0]["host_ip"], "127.0.0.1")
        self.assertEqual(config["services"]["web"]["ports"][0]["host_ip"], "127.0.0.1")
        self.assertEqual({item["source"] for item in api["secrets"]}, {provider.lower() + "_api_key" for provider in PROVIDERS})
        self.assertNotIn("secrets", config["services"]["web"])
        self.assertFalse(any(name.endswith("_API_KEY") for name in api["environment"]))

    def test_each_exact_model_and_key_file_path_is_required_for_both_live_stacks(self):
        for stack in ("local", "public"):
            for field in [*(name + "_MODEL" for name in WORKSPACES), *(name + "_API_KEY_FILE" for name in PROVIDERS)]:
                for value in (None, ""):
                    with self.subTest(stack=stack, field=field, value=value):
                        environment = dict(self.environment)
                        if value is None:
                            environment.pop(field)
                        else:
                            environment[field] = value
                        result = self.render(stack, environment=environment)
                        self.assertNotEqual(result.returncode, 0)
                        self.assertNotIn("synthetic-never-in-compose", result.stdout + result.stderr)

    def test_operator_limits_reach_both_backends_from_private_env_file(self):
        controls = {
            "TAIP_AI_TIMEOUT_SECONDS": "45", "TAIP_AI_MAX_OUTPUT_TOKENS": "700",
            "TAIP_AI_TEMPERATURE": "0.1", "TAIP_AI_MAX_RESPONSE_BYTES": "130000",
            "TAIP_AI_MAX_PROMPT_BYTES": "9000", "TAIP_AI_MAX_INPUT_BYTES": "44000",
            "TAIP_AI_MAX_REQUEST_BYTES": "80000",
        }
        for prefix in (*WORKSPACES, "QWEN", "OPENAI", "OPENROUTER"):
            for name, value in (("REQUESTS_PER_MINUTE", "3"), ("REQUESTS_PER_DAY", "8"),
                                ("TOKENS_PER_MINUTE", "24000"), ("MAX_CONCURRENT", "1"),
                                ("WARNING_FRACTION", "0.5")):
                controls[f"{prefix}_{name}"] = value
        limits = self.base / "limits.env"
        limits.write_text("".join(f"{key}={value}\n" for key, value in controls.items()), encoding="utf-8")
        for stack, backend in (("public", "core"), ("local", "api")):
            with self.subTest(stack=stack):
                services = self.config(stack, extra_env_file=limits)["services"]
                self.assertEqual({key: services[backend]["environment"][key] for key in controls}, controls)
                self.assertFalse(any(key in services["web"].get("environment", {}) for key in controls))

    def test_retired_provider_credentials_cannot_replace_groq(self):
        for retired in ("OPENAI", "OPENROUTER"):
            environment = dict(self.environment)
            environment[retired + "_API_KEY_FILE"] = environment.pop("GROQ_API_KEY_FILE")
            for stack in ("public", "local"):
                with self.subTest(stack=stack, retired=retired):
                    result = self.render(stack, environment=environment)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("GROQ_API_KEY_FILE", result.stderr)

    def test_base_stacks_stay_mock_without_provider_secret_mounts(self):
        for stack, service in (("public", "core"), ("local", "api")):
            with self.subTest(stack=stack):
                config = self.config(stack, live=False)
                self.assertEqual(config["services"][service]["environment"]["TAIP_LIVE_AI"], "false")
                self.assertTrue(all(not name.endswith("_api_key") for name in config.get("secrets", {})))

    def test_cloudflare_stacks_mount_one_additional_backend_only_secret(self):
        token = self.base / "workers-ai-token"
        token.write_text("synthetic-workers-token", encoding="utf-8")
        environment = {**self.environment, "CLOUDFLARE_ACCOUNT_ID": "a" * 32,
                       "CLOUDFLARE_API_TOKEN_FILE": str(token), "LLAMA_REQUESTS_PER_DAY": "10",
                       "LLAMA_JSON_SCHEMA": "false"}
        environment.pop("GEMMA_MODEL")
        for stack, backend in (("public", "core"), ("local", "api")):
            with self.subTest(stack=stack):
                config = self.config(stack, cloudflare=True, environment=environment)
                services = config["services"]
                settings = services[backend]["environment"]
                self.assertEqual(settings["CLOUDFLARE_ACCOUNT_ID"], "a" * 32)
                self.assertEqual(settings["CLOUDFLARE_API_TOKEN_FILE"], "/run/secrets/cloudflare_api_token")
                self.assertEqual(settings["LLAMA_REQUESTS_PER_DAY"], "10")
                self.assertEqual(settings["LLAMA_JSON_SCHEMA"], "false")
                self.assertNotIn("CLOUDFLARE_API_TOKEN", settings)
                self.assertEqual(Path(config["secrets"]["cloudflare_api_token"]["file"]), token)
                for name, service in services.items():
                    mounts = {entry["source"] for entry in service.get("secrets", [])}
                    self.assertEqual("cloudflare_api_token" in mounts, name == backend)
                self.assertNotIn("synthetic-workers-token", json.dumps(config))
                for field in ("CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN_FILE"):
                    incomplete = {key: value for key, value in environment.items() if key != field}
                    result = self.render(stack, cloudflare=True, environment=incomplete)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(field, result.stderr)


if __name__ == "__main__":
    unittest.main()
