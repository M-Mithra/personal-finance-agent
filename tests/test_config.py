"""Central configuration: defaults < environment < explicit overrides."""

from __future__ import annotations

import unittest

from personal_finance_agent.config import AppConfig, ConfigError, load_config


class TestLoadConfig(unittest.TestCase):
    def test_defaults(self) -> None:
        config = load_config({})
        self.assertEqual(config, AppConfig())
        self.assertIsNone(config.provider)
        self.assertEqual(config.log_level, "WARNING")
        self.assertEqual(config.timeout, 120.0)

    def test_environment_values_are_parsed(self) -> None:
        config = load_config({
            "PFA_CSV": "/tmp/x.csv",
            "PFA_PROVIDER": "ollama",
            "PFA_TIMEOUT": "30",
            "PFA_MAX_MODEL_STEPS": "3",
            "PFA_LOG_LEVEL": "info",
            "PFA_LOG_FORMAT": "json",
            "PFA_LOG_REQUEST_TEXT": "yes",
        })
        self.assertEqual(config.csv_path, "/tmp/x.csv")
        self.assertEqual(config.provider, "ollama")
        self.assertEqual(config.timeout, 30.0)
        self.assertEqual(config.max_model_steps, 3)
        self.assertEqual(config.log_level, "INFO")
        self.assertEqual(config.log_format, "json")
        self.assertTrue(config.log_request_text)

    def test_overrides_beat_environment_and_none_falls_through(self) -> None:
        env = {"PFA_PROVIDER": "ollama", "PFA_TIMEOUT": "30"}
        config = load_config(env, provider="gemini", timeout=None)
        self.assertEqual(config.provider, "gemini")
        self.assertEqual(config.timeout, 30.0)

    def test_empty_environment_value_means_unset(self) -> None:
        self.assertIsNone(load_config({"PFA_PROVIDER": ""}).provider)

    def test_invalid_values_name_the_setting(self) -> None:
        cases = {
            "PFA_TIMEOUT": "soon",
            "PFA_LOG_REQUEST_TEXT": "maybe",
        }
        for variable, value in cases.items():
            with self.assertRaises(ConfigError) as ctx:
                load_config({variable: value})
            self.assertIn(variable, str(ctx.exception))
        for env in ({"PFA_PROVIDER": "openai"}, {"PFA_TIMEOUT": "0"},
                    {"PFA_MAX_TOOL_CALLS": "0"}, {"PFA_LOG_LEVEL": "LOUD"},
                    {"PFA_LOG_FORMAT": "xml"}):
            with self.assertRaises(ConfigError):
                load_config(env)

    def test_unknown_override_rejected(self) -> None:
        with self.assertRaises(TypeError):
            load_config({}, api_key="x")

    def test_summary_holds_no_secrets(self) -> None:
        config = load_config({"GEMINI_API_KEY": "sk-secret", "PFA_PROVIDER": "gemini"})
        self.assertNotIn("sk-secret", repr(config.summary()))
        self.assertEqual(config.summary()["provider"], "gemini")

    def test_llm_loop_config_applies_limits(self) -> None:
        loop = load_config({"PFA_MAX_MODEL_STEPS": "2", "PFA_MAX_TOOL_CALLS": "1"}).llm_loop_config()
        self.assertEqual((loop.max_model_steps, loop.max_tool_calls), (2, 1))
        self.assertEqual(loop.retry_invalid, 1)  # untouched budgets keep DEC-023 defaults


if __name__ == "__main__":
    unittest.main()
