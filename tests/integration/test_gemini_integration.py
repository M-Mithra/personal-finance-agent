"""Live Gemini integration test (skipped unless a Gemini API key is set).

This test requires a valid ``GEMINI_API_KEY`` environment variable and network
access to the Gemini API. It is intentionally excluded from the deterministic
unit-test path and only runs when live tests are enabled and the key is present, e.g.::

    PFA_LIVE_TESTS=1 GEMINI_API_KEY=... uv run python -m unittest discover -s tests/integration -t .

Set ``GEMINI_MODEL`` to override the model under test.
"""

from __future__ import annotations

import os
import unittest

from . import LIVE_TESTS_ENABLED, LIVE_TESTS_SKIP_REASON

MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")


@unittest.skipUnless(LIVE_TESTS_ENABLED, LIVE_TESTS_SKIP_REASON)
@unittest.skipUnless(os.environ.get("GEMINI_API_KEY"), "GEMINI_API_KEY not set")
class TestLiveGeminiAdapter(unittest.TestCase):
    def test_live_final_response(self) -> None:
        from personal_finance_agent.llm import LLMRequest
        from personal_finance_agent.llm.gemini import GeminiLLMClient

        client = GeminiLLMClient(model=MODEL, timeout=60.0)
        response = client.complete(LLMRequest(user_request="Reply with exactly: OK"))
        self.assertEqual(response.response_type, "final_response")
        assert response.content is not None
        self.assertTrue(response.content.strip())
        self.assertEqual(response.metadata.provider, "gemini")


if __name__ == "__main__":
    unittest.main()