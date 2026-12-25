"""Tests for the provider-neutral LLM abstraction and fake client.

Covers the LLM client interface, structured model responses, tool call
representation, the deterministic FakeLLMClient (including failure modes),
request/context representation, tool definitions, and the Agent Runtime
injection boundary.
"""

from __future__ import annotations

import os
import unittest
from typing import Any
from unittest.mock import MagicMock

from personal_finance_agent.llm import (
    DEFAULT_TOOL_DEFINITIONS,
    ConversationTurn,
    ContextLengthError,
    FakeLLMClient,
    GeminiLLMClient,
    InvalidModelResponseError,
    LLMRequest,
    LLMError,
    MalformedModelResponseError,
    ModelMetadata,
    ModelResponse,
    ModelTimeoutError,
    ModelUnavailableError,
    RESPONSE_TYPE_FINAL,
    RESPONSE_TYPE_TOOL_CALL,
    ResponseSequenceExhaustedError,
    ToolCall,
    tool_definition_for,
    validate_model_response,
)
from personal_finance_agent.runtime.agent import Agent, run
from personal_finance_agent.runtime.state import (
    Observation,
    VerificationRecord,
)
from personal_finance_agent.runtime.tools import TOOLS
from personal_finance_agent.verification import VerificationResult

from tests.support import standard_transactions


def _sample_request(
    *,
    observations: tuple[object, ...] = (),
    verification: tuple[object, ...] = (),
) -> LLMRequest:
    """Build a populated LLMRequest for context tests."""
    return LLMRequest(
        user_request="Why did my September spending increase?",
        intent="spending_change_explanation",
        tool_definitions=DEFAULT_TOOL_DEFINITIONS,
        observations=observations,
        verification=verification,
        conversation=(
            ConversationTurn(role="user", content="How much did I spend in August?"),
            ConversationTurn(role="assistant", content="Total for 2025-08."),
        ),
        system_instruction="You are a grounded personal-finance analysis agent.",
        state_summary={
            "periods": ("2025-09", "2025-08"),
            "completed_actions": ["period_comparison"],
        },
    )


# --- B. FakeLLMClient --------------------------------------------------------


class TestFakeLLMClient(unittest.TestCase):
    """B. FakeLLMClient: sequencing, recording, failure modes."""

    def test_sequential_responses_in_order(self) -> None:
        fake = FakeLLMClient(
            [
                FakeLLMClient.tool_call("period_comparison", {"period_b": "2025-09"}),
                FakeLLMClient.tool_call("category_analysis", {"period": "2025-09"}),
                FakeLLMClient.tool_call("merchant_analysis", {"period": "2025-09"}),
                FakeLLMClient.final_response("September increased due to Shopping."),
            ]
        )
        request = _sample_request()
        names = [fake.complete(request).tool_call.name for _ in range(3)]
        self.assertEqual(
            names, ["period_comparison", "category_analysis", "merchant_analysis"]
        )
        final = fake.complete(request)
        self.assertEqual(final.response_type, RESPONSE_TYPE_FINAL)
        self.assertEqual(final.content, "September increased due to Shopping.")

    def test_requests_recorded_with_context(self) -> None:
        fake = FakeLLMClient([FakeLLMClient.final_response("ok")])
        fake.complete(_sample_request())
        self.assertEqual(len(fake.requests), 1)
        recorded = fake.requests[0]
        self.assertEqual(
            recorded.user_request, "Why did my September spending increase?"
        )
        self.assertEqual(recorded.intent, "spending_change_explanation")
        self.assertEqual(recorded.tool_definitions, DEFAULT_TOOL_DEFINITIONS)

    def test_model_identifier(self) -> None:
        fake = FakeLLMClient()
        self.assertEqual(fake.model_identifier, "fake-llm-client")
        custom = FakeLLMClient(model_identifier="scripted-model-v1")
        self.assertEqual(custom.model_identifier, "scripted-model-v1")

    def test_exhausted_response_sequence(self) -> None:
        fake = FakeLLMClient([FakeLLMClient.final_response("ok")])
        fake.complete(_sample_request())
        self.assertEqual(fake.remaining, 0)
        with self.assertRaises(ResponseSequenceExhaustedError):
            fake.complete(_sample_request())
        # The failed call was still recorded.
        self.assertEqual(len(fake.requests), 2)

    def test_explicit_model_error_is_raised(self) -> None:
        fake = FakeLLMClient([ModelUnavailableError("provider down")])
        with self.assertRaises(ModelUnavailableError):
            fake.complete(_sample_request())
        # Subsequent calls also raise LLMError (sequence exhausted).
        with self.assertRaises(LLMError):
            fake.complete(_sample_request())

    def test_timeout_error_is_raised(self) -> None:
        fake = FakeLLMClient([ModelTimeoutError("timed out after 30s")])
        with self.assertRaises(ModelTimeoutError):
            fake.complete(_sample_request())

    def test_malformed_response_behavior(self) -> None:
        # A scripted non-ModelResponse simulates unparseable model output.
        fake = FakeLLMClient(["this is not structured output"])
        with self.assertRaises(MalformedModelResponseError):
            fake.complete(_sample_request())
        self.assertEqual(len(fake.requests), 1)

    def test_invalid_response_not_silently_corrected(self) -> None:
        # The fake returns an invalid response verbatim; validation must catch it.
        invalid = ModelResponse(response_type="bogus")
        fake = FakeLLMClient([invalid])
        returned = fake.complete(_sample_request())
        self.assertIs(returned, invalid)
        with self.assertRaises(InvalidModelResponseError):
            validate_model_response(returned)

    def test_reason_and_generate_response_consume_sequence(self) -> None:
        fake = FakeLLMClient(
            [
                FakeLLMClient.tool_call("period_comparison"),
                FakeLLMClient.final_response("done"),
            ]
        )
        self.assertEqual(
            fake.reason(_sample_request()).response_type, RESPONSE_TYPE_TOOL_CALL
        )
        self.assertEqual(
            fake.generate_response(_sample_request()).response_type, RESPONSE_TYPE_FINAL
        )
# --- C. Request / context representation -------------------------------------


class TestRequestContext(unittest.TestCase):
    """C. Context: request, tools, observations, verification, no raw data."""

    def test_user_request_represented(self) -> None:
        request = _sample_request()
        self.assertEqual(
            request.user_request, "Why did my September spending increase?"
        )
        self.assertEqual(request.intent, "spending_change_explanation")

    def test_tools_represented(self) -> None:
        definitions = _sample_request().tool_definitions
        names = [definition.name for definition in definitions]
        self.assertEqual(
            names,
            [
                "spending_summary",
                "category_analysis",
                "period_comparison",
                "merchant_analysis",
                "noteworthy_transactions",
            ],
        )
        comparison = tool_definition_for("period_comparison")
        self.assertIsNotNone(comparison)
        self.assertIn("period_a", [a.name for a in comparison.arguments])
        self.assertIn("period_b", [a.name for a in comparison.arguments])

    def test_observations_represented(self) -> None:
        observation = Observation(
            action_name="period_comparison",
            success=True,
            result={"total_a": "10", "total_b": "20"},
        )
        request = _sample_request(observations=(observation,))
        self.assertEqual(len(request.observations), 1)
        recorded = request.observations[0]
        self.assertEqual(recorded.action_name, "period_comparison")
        self.assertTrue(recorded.success)

    def test_verification_information_represented(self) -> None:
        verification = VerificationRecord(
            action_name="period_comparison",
            status="passed",
            trust="verified",
            detail=VerificationResult(
                target="period_comparison", status="passed", checks=()
            ),
        )
        request = _sample_request(verification=(verification,))
        self.assertEqual(len(request.verification), 1)
        self.assertEqual(request.verification[0].trust, "verified")

    def test_conversation_context_represented(self) -> None:
        request = _sample_request()
        self.assertEqual(len(request.conversation), 2)
        self.assertEqual(request.conversation[0].role, "user")

    def test_system_instruction_represented(self) -> None:
        request = _sample_request()
        self.assertIn("grounded", request.system_instruction)

    def test_raw_transactions_not_included(self) -> None:
        # LLMRequest has no field that can carry transaction records.
        request = _sample_request()
        field_names = set(request.__dataclass_fields__.keys())
        self.assertNotIn("transactions", field_names)
        self.assertNotIn("transactions", request.extra)
        self.assertNotIn("transactions", request.state_summary)

    def test_tool_definitions_match_registered_tools(self) -> None:
        registered = set(TOOLS.keys())
        described = {definition.name for definition in DEFAULT_TOOL_DEFINITIONS}
        self.assertEqual(described, registered)
# --- D. Agent Runtime injection boundary -------------------------------------


class TestRuntimeInjection(unittest.TestCase):
    """D. Runtime accepts/injects an LLM client without breaking determinism."""

    def test_default_deterministic_path_unchanged(self) -> None:
        transactions = standard_transactions()
        state = run("How much did I spend in August?", transactions)
        self.assertEqual(state.intent.value, "spending_summary")
        self.assertEqual(state.response_status.value, "verified")
        self.assertIsNone(state.model_identifier)
        self.assertIn("USD 400.00", state.response)

    def test_injected_client_does_not_break_execution(self) -> None:
        transactions = standard_transactions()
        fake = FakeLLMClient()
        state = run(
            "How much did I spend in August?",
            transactions,
            llm_client=fake,
        )
        self.assertEqual(state.intent.value, "spending_summary")
        self.assertEqual(state.response_status.value, "verified")
        self.assertEqual(state.model_identifier, "fake-llm-client")
        # Deterministic phase: the injected client is recorded, not called.
        self.assertEqual(fake.requests, [])

    def test_injected_result_matches_deterministic_result(self) -> None:
        transactions = standard_transactions()
        request = "Compare August and September spending."
        baseline = run(request, transactions)
        injected = run(request, transactions, llm_client=FakeLLMClient())
        self.assertEqual(baseline.response, injected.response)
        self.assertEqual(baseline.intent, injected.intent)
        self.assertEqual(
            [a.name for a in baseline.plan], [a.name for a in injected.plan]
        )
        self.assertEqual(
            baseline.verification_records, injected.verification_records
        )

    def test_agent_wrapper_accepts_client(self) -> None:
        transactions = standard_transactions()
        fake = FakeLLMClient()
        agent = Agent(transactions, llm_client=fake)
        self.assertTrue(agent.has_llm_client)
        state = agent.execute("What were my largest expenses in September?")
        self.assertEqual(state.model_identifier, "fake-llm-client")
        self.assertEqual(state.intent.value, "noteworthy_transactions")

    def test_agent_without_client_has_no_llm(self) -> None:
        agent = Agent(standard_transactions())
        self.assertFalse(agent.has_llm_client)
        self.assertIsNone(agent.llm_client)
        state = agent.execute("How much did I spend in August?")
        self.assertIsNone(state.model_identifier)

    def test_unsupported_request_with_client(self) -> None:
        # A client may be injected even when no request matches; no model call.
        fake = FakeLLMClient()
        state = run(
            "This request is not supported.",
            standard_transactions(),
            llm_client=fake,
        )
        self.assertEqual(state.response_status.value, "unsupported")
        self.assertEqual(state.model_identifier, "fake-llm-client")
        self.assertEqual(fake.requests, [])

    def test_custom_model_identifier_recorded(self) -> None:
        fake = FakeLLMClient(model_identifier="scripted-model-v1")
        state = run(
            "Compare August and September spending.",
            standard_transactions(),
            llm_client=fake,
        )
        self.assertEqual(state.model_identifier, "scripted-model-v1")


# --- E. GeminiLLMClient --------------------------------------------------------


try:
    import google.genai  # noqa: F401  (optional 'gemini' extra)

    _HAS_GENAI = True
except ImportError:
    _HAS_GENAI = False


@unittest.skipUnless(_HAS_GENAI, "google-genai not installed (install the 'gemini' extra)")
class TestGeminiLLMClient(unittest.TestCase):
    """E. GeminiLLMClient: interface compliance and request/response mapping."""

    def setUp(self) -> None:
        # Provide a dummy API key so unit tests never need a real Gemini key.
        self._old_key = os.environ.get("GEMINI_API_KEY")
        os.environ["GEMINI_API_KEY"] = "test-key-for-unit-tests"

    def tearDown(self) -> None:
        if self._old_key is None:
            os.environ.pop("GEMINI_API_KEY", None)
        else:
            os.environ["GEMINI_API_KEY"] = self._old_key

    def _client(self, **kwargs: object) -> "GeminiLLMClient":
        """Build a client with a mocked google.genai SDK (no network)."""
        client = GeminiLLMClient(model="gemini-3.7-flash", api_key="test-key", **kwargs)
        client._genai = None
        client._client = MagicMock()
        return client

    def _text_response(self, text: str = "Response", *, usage: bool = True) -> Any:
        """A realistic Gemini text response built from the current SDK types."""
        from google.genai import types

        return types.GenerateContentResponse(
            candidates=[
                types.Candidate(
                    content=types.Content(parts=[types.Part(text=text)]),
                    index=0,
                )
            ],
            model_version="gemini-3.7-flash",
            usage_metadata=(
                types.GenerateContentResponseUsageMetadata(
                    prompt_token_count=12,
                    candidates_token_count=8,
                    total_token_count=20,
                )
                if usage
                else None
            ),
        )

    def _tool_call_response(self, name: str, arguments: dict) -> Any:
        """A realistic Gemini function-call response from the current SDK types."""
        from google.genai import types

        return types.GenerateContentResponse(
            candidates=[
                types.Candidate(
                    content=types.Content(
                        parts=[
                            types.Part(
                                function_call=types.FunctionCall(name=name, args=arguments)
                            )
                        ]
                    ),
                    index=0,
                )
            ],
            model_version="gemini-3.7-flash",
        )

    # -- model identifier -------------------------------------------------------

    def test_model_identifier(self) -> None:
        client = self._client()
        self.assertEqual(client.model_identifier, "gemini:gemini-3.7-flash")

    def test_model_identifier_custom_model(self) -> None:
        client = GeminiLLMClient(model="gemini-2.5-pro", api_key="test-key")
        self.assertEqual(client.model_identifier, "gemini:gemini-2.5-pro")

    # -- interface compliance ---------------------------------------------------

    def test_interface_compliance(self) -> None:
        from personal_finance_agent.llm.client import LLMClient

        client = self._client()
        self.assertIsInstance(client, LLMClient)
        self.assertIsInstance(client.model_identifier, str)
        self.assertTrue(client.model_identifier)
        for method in ("complete", "reason", "generate_response"):
            self.assertTrue(callable(getattr(client, method)))

    # -- authentication / configuration ----------------------------------------

    def test_api_key_read_from_environment(self) -> None:
        # setUp already set GEMINI_API_KEY; no explicit key is required.
        client = GeminiLLMClient(model="gemini-3.7-flash")
        self.assertEqual(client.model_identifier, "gemini:gemini-3.7-flash")

    def test_missing_api_key_is_configuration_error(self) -> None:
        os.environ.pop("GEMINI_API_KEY", None)
        with self.assertRaises(ModelUnavailableError) as ctx:
            GeminiLLMClient(model="gemini-3.7-flash")
        self.assertIn("GEMINI_API_KEY", str(ctx.exception))

    def test_explicit_api_key_overrides_environment(self) -> None:
        client = GeminiLLMClient(model="gemini-3.7-flash", api_key="explicit-key")
        self.assertEqual(client._api_key, "explicit-key")

    # -- request mapping ---------------------------------------------------------

    def test_llm_request_maps_contents_and_config(self) -> None:
        """LLMRequest context is converted into Gemini contents + config."""
        client = self._client()
        request = LLMRequest(
            user_request="Why did my September spending increase?",
            intent="spending_change_explanation",
            tool_definitions=DEFAULT_TOOL_DEFINITIONS,
            system_instruction="You are a grounded personal-finance analysis agent.",
            state_summary={"periods": ["2025-09", "2025-08"]},
        )
        client._client.models.generate_content.return_value = self._text_response()
        result = client.complete(request)
        self.assertEqual(result.response_type, RESPONSE_TYPE_FINAL)

        called = client._client.models.generate_content.call_args.kwargs
        self.assertEqual(called["model"], "gemini-3.7-flash")
        contents = called["contents"]
        self.assertEqual([c.role for c in contents], ["user"])
        user_text = contents[-1].parts[0].text
        self.assertIn(request.user_request, user_text)
        self.assertIn("spending_change_explanation", user_text)

        config = called["config"]
        self.assertEqual(
            config.system_instruction,
            "You are a grounded personal-finance analysis agent.",
        )
        self.assertEqual(
            [d.name for d in config.tools[0].function_declarations],
            [d.name for d in DEFAULT_TOOL_DEFINITIONS],
        )
        self.assertEqual(config.http_options.timeout, 120_000)  # google-genai expects milliseconds

    def test_client_default_system_instruction_when_request_omits(self) -> None:
        client = self._client(system_instruction="Client default instruction.")
        client._client.models.generate_content.return_value = self._text_response()
        client.complete(LLMRequest(user_request="Q"))
        called = client._client.models.generate_content.call_args.kwargs
        self.assertEqual(
            called["config"].system_instruction, "Client default instruction."
        )

    def test_generation_config_and_safety_settings_forwarded(self) -> None:
        from google.genai import types

        client = self._client(
            generation_config={"temperature": 0.2, "max_output_tokens": 512},
            safety_settings=[
                types.SafetySetting(
                    category=types.HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT,
                    threshold=types.HarmBlockThreshold.BLOCK_ONLY_HIGH,
                )
            ],
        )
        client._client.models.generate_content.return_value = self._text_response()
        client.complete(_sample_request())
        config = client._client.models.generate_content.call_args.kwargs["config"]
        self.assertEqual(config.temperature, 0.2)
        self.assertEqual(config.max_output_tokens, 512)
        self.assertIsNotNone(config.safety_settings)
        self.assertEqual(
            config.safety_settings[0].threshold,
            types.HarmBlockThreshold.BLOCK_ONLY_HIGH,
        )
        self.assertEqual(config.http_options.timeout, 120_000)  # google-genai expects milliseconds

    def test_sub_second_timeout_rounds_up_to_one_second_in_ms(self) -> None:
        client = GeminiLLMClient(model="gemini-3.7-flash", api_key="test-key", timeout=0.4)
        client._genai = None
        client._client = MagicMock()
        client._client.models.generate_content.return_value = self._text_response()
        client.complete(_sample_request())
        config = client._client.models.generate_content.call_args.kwargs["config"]
        self.assertEqual(config.http_options.timeout, 1_000)  # 0.4s rounds up to the 1s floor, in ms

    # -- system instruction mapping ------------------------------------------------

    def test_system_instruction_mapping(self) -> None:
        """Request system instruction goes to config, not into content turns."""
        client = self._client()
        client._client.models.generate_content.return_value = self._text_response()
        client.complete(_sample_request())

        called = client._client.models.generate_content.call_args.kwargs
        config = called["config"]
        self.assertEqual(
            config.system_instruction,
            "You are a grounded personal-finance analysis agent.",
        )
        for content in called["contents"]:
            self.assertNotEqual(content.role, "system")

    # -- tool / function declaration mapping ---------------------------------------

    def test_tool_function_declaration_mapping(self) -> None:
        """ToolDefinition maps to Gemini function declarations unchanged."""
        from google.genai import types

        client = self._client()
        client._client.models.generate_content.return_value = self._text_response()
        client.complete(_sample_request())

        config = client._client.models.generate_content.call_args.kwargs["config"]
        self.assertEqual(len(config.tools), 1)
        declarations = config.tools[0].function_declarations
        self.assertEqual(
            [d.name for d in declarations],
            [d.name for d in DEFAULT_TOOL_DEFINITIONS],
        )
        by_name = {d.name: d for d in declarations}
        for definition in DEFAULT_TOOL_DEFINITIONS:
            decl = by_name[definition.name]
            self.assertEqual(decl.description, definition.description)
            self.assertEqual(decl.parameters.type, types.Type.OBJECT)
            self.assertEqual(
                set(decl.parameters.properties.keys()),
                {a.name for a in definition.arguments},
            )
            self.assertEqual(
                set(decl.parameters.required or []),
                {a.name for a in definition.arguments if a.required},
            )

        noteworthy = by_name["noteworthy_transactions"]
        self.assertEqual(
            noteworthy.parameters.properties["period"].type, types.Type.STRING
        )
        self.assertEqual(
            noteworthy.parameters.properties["limit"].type, types.Type.INTEGER
        )
        self.assertIn("period", noteworthy.parameters.required or [])
        self.assertNotIn("limit", noteworthy.parameters.required or [])

    def test_empty_tool_definitions_omits_tools(self) -> None:
        client = self._client()
        client._client.models.generate_content.return_value = self._text_response()
        client.complete(LLMRequest(user_request="Hi", tool_definitions=()))
        called = client._client.models.generate_content.call_args.kwargs
        self.assertIsNone(called["config"].tools)

    # -- conversation context ------------------------------------------------------

    def test_conversation_context_mapping(self) -> None:
        """user/assistant turns become contents; system turns fold into instruction."""
        client = self._client()
        request = LLMRequest(
            user_request="Now compare with September.",
            tool_definitions=(),
            conversation=(
                ConversationTurn(role="user", content="How much in August?"),
                ConversationTurn(role="assistant", content="August total USD 400.00."),
                ConversationTurn(role="system", content="Answer only from verified observations."),
            ),
            system_instruction="You are grounded.",
        )
        client._client.models.generate_content.return_value = self._text_response()
        client.complete(request)

        called = client._client.models.generate_content.call_args.kwargs
        contents = called["contents"]
        self.assertEqual([c.role for c in contents], ["user", "model", "user"])
        self.assertIn("How much in August?", contents[0].parts[0].text)
        self.assertIn("August total USD 400.00.", contents[1].parts[0].text)
        config = called["config"]
        self.assertIn("You are grounded.", config.system_instruction)
        self.assertIn(
            "Answer only from verified observations.", config.system_instruction
        )

    def test_observations_verification_state_summary_mapping(self) -> None:
        """Observations, verification, and state are embedded in the user message."""
        import json

        client = self._client()
        request = LLMRequest(
            user_request="Please analyze my spending.",
            intent="spending_change_explanation",
            tool_definitions=(),
            observations=(
                {
                    "action_name": "spending_summary",
                    "success": True,
                    "result_summary": {"type": "spending_summary", "total": "400.00"},
                },
            ),
            verification=(
                {"action_name": "spending_summary", "trust": "verified"},
            ),
            state_summary={
                "periods": ["2025-08"],
                "completed_actions": ["spending_summary"],
            },
        )
        client._client.models.generate_content.return_value = self._text_response()
        client.complete(request)

        called = client._client.models.generate_content.call_args.kwargs
        user_text = called["contents"][-1].parts[0].text
        self.assertIn("Please analyze my spending.", user_text)
        embedded = user_text.split("Context:\n", 1)[1]
        context = json.loads(embedded)
        self.assertEqual(context["intent"], "spending_change_explanation")
        self.assertEqual(
            context["observations"][0]["result_summary"]["total"], "400.00"
        )
        self.assertEqual(context["verification"][0]["trust"], "verified")
        self.assertEqual(context["state"]["completed_actions"], ["spending_summary"])

    # -- response parsing --------------------------------------------------------

    def test_function_call_response_parsing(self) -> None:
        """Gemini function_call parts become ModelResponse.tool_call_request."""
        client = self._client()
        client._client.models.generate_content.return_value = self._tool_call_response(
            "period_comparison",
            {"period_a": "2025-08", "period_b": "2025-09"},
        )
        result = client.complete(_sample_request())
        self.assertEqual(result.response_type, RESPONSE_TYPE_TOOL_CALL)
        self.assertEqual(result.tool_call.name, "period_comparison")
        self.assertEqual(
            result.tool_call.arguments,
            {"period_a": "2025-08", "period_b": "2025-09"},
        )
        self.assertEqual(result.metadata.provider, "gemini")
        self.assertIsNone(result.content)

    def test_function_call_without_arguments_maps_to_empty_dict(self) -> None:
        from google.genai import types

        response = types.GenerateContentResponse(
            candidates=[
                types.Candidate(
                    content=types.Content(
                        parts=[
                            types.Part(
                                function_call=types.FunctionCall(name="spending_summary")
                            )
                        ]
                    ),
                    index=0,
                )
            ]
        )
        client = self._client()
        client._client.models.generate_content.return_value = response
        result = client.complete(_sample_request())
        self.assertEqual(result.response_type, RESPONSE_TYPE_TOOL_CALL)
        self.assertEqual(result.tool_call.name, "spending_summary")
        self.assertEqual(result.tool_call.arguments, {})

    def test_text_response_parsing(self) -> None:
        """Plain Gemini text becomes ModelResponse.final_response."""
        client = self._client()
        client._client.models.generate_content.return_value = self._text_response(
            "Total spending in August was USD 400.00.", usage=False
        )
        result = client.complete(_sample_request())
        self.assertEqual(result.response_type, RESPONSE_TYPE_FINAL)
        self.assertEqual(result.content, "Total spending in August was USD 400.00.")
        self.assertIsNone(result.tool_call)
        self.assertEqual(result.metadata.provider, "gemini")

    def test_metadata_includes_usage_and_model_version(self) -> None:
        client = self._client()
        client._client.models.generate_content.return_value = self._text_response(
            "OK"
        )
        result = client.complete(_sample_request())
        metadata = result.metadata
        self.assertIsNotNone(metadata)
        self.assertEqual(metadata.provider, "gemini")
        self.assertEqual(metadata.model_identifier, "gemini:gemini-3.7-flash")
        self.assertEqual(metadata.usage["prompt_token_count"], 12)
        self.assertEqual(metadata.usage["candidates_token_count"], 8)
        self.assertEqual(metadata.usage["total_token_count"], 20)
        self.assertEqual(metadata.extra["model_version"], "gemini-3.7-flash")

    def test_metadata_without_usage_is_empty(self) -> None:
        client = self._client()
        client._client.models.generate_content.return_value = self._text_response(
            "OK", usage=False
        )
        result = client.complete(_sample_request())
        self.assertEqual(result.metadata.usage, {})

    def test_thought_parts_excluded_from_text(self) -> None:
        from google.genai import types

        response = types.GenerateContentResponse(
            candidates=[
                types.Candidate(
                    content=types.Content(
                        parts=[
                            types.Part(text="internal chain of thought", thought=True),
                            types.Part(text="Final answer."),
                        ]
                    ),
                    index=0,
                )
            ]
        )
        client = self._client()
        client._client.models.generate_content.return_value = response
        result = client.complete(_sample_request())
        self.assertEqual(result.content, "Final answer.")

    # -- malformed responses -------------------------------------------------------

    def test_malformed_response_no_candidates(self) -> None:
        client = self._client()
        empty = MagicMock()
        empty.candidates = []
        client._client.models.generate_content.return_value = empty
        with self.assertRaises(MalformedModelResponseError):
            client.complete(_sample_request())

    def test_malformed_response_no_parts(self) -> None:
        client = self._client()
        no_parts = MagicMock()
        no_parts.candidates = [MagicMock(content=MagicMock(parts=None))]
        client._client.models.generate_content.return_value = no_parts
        with self.assertRaises(MalformedModelResponseError):
            client.complete(_sample_request())

    def test_malformed_response_no_tool_call_and_no_text(self) -> None:
        client = self._client()
        empty_part = MagicMock()
        empty_part.function_call = None
        empty_part.text = None
        empty_part.thought = False
        weird = MagicMock()
        weird.candidates = [MagicMock(content=MagicMock(parts=[empty_part]))]
        client._client.models.generate_content.return_value = weird
        with self.assertRaises(InvalidModelResponseError):
            client.complete(_sample_request())

    # -- error mapping ---------------------------------------------------------------

    def test_timeout_error_mapping(self) -> None:
        import httpx

        client = self._client()
        client._client.models.generate_content.side_effect = httpx.ReadTimeout(
            "read timed out"
        )
        with self.assertRaises(ModelTimeoutError):
            client.complete(_sample_request())

    def test_network_error_mapping(self) -> None:
        import httpx

        client = self._client()
        client._client.models.generate_content.side_effect = httpx.ConnectError(
            "connection refused"
        )
        with self.assertRaises(ModelUnavailableError):
            client.complete(_sample_request())

    def test_authentication_error_mapping(self) -> None:
        from google.genai import errors as genai_errors

        client = self._client()
        client._client.models.generate_content.side_effect = genai_errors.ClientError(
            403, {"message": "API key not valid. Please pass a valid API key."}
        )
        with self.assertRaises(ModelUnavailableError) as ctx:
            client.complete(_sample_request())
        self.assertIn("authentication", str(ctx.exception).lower())

    def test_invalid_api_key_http_400_maps_to_authentication(self) -> None:
        from google.genai import errors as genai_errors

        client = self._client()
        client._client.models.generate_content.side_effect = genai_errors.ClientError(
            400, {"message": "API key not valid."}
        )
        with self.assertRaises(ModelUnavailableError):
            client.complete(_sample_request())

    def test_context_length_error_mapping(self) -> None:
        from google.genai import errors as genai_errors

        client = self._client()
        client._client.models.generate_content.side_effect = genai_errors.ClientError(
            400, {"message": "Prompt exceeded the maximum input token limit."}
        )
        with self.assertRaises(ContextLengthError):
            client.complete(_sample_request())

    def test_rate_limit_error_mapping(self) -> None:
        from google.genai import errors as genai_errors

        client = self._client()
        client._client.models.generate_content.side_effect = genai_errors.ClientError(
            429, {"message": "Quota exceeded for API request."}
        )
        with self.assertRaises(ModelUnavailableError) as ctx:
            client.complete(_sample_request())
        self.assertIn("rate limit", str(ctx.exception).lower())

    def test_model_not_found_error_mapping(self) -> None:
        from google.genai import errors as genai_errors

        client = self._client()
        client._client.models.generate_content.side_effect = genai_errors.ClientError(
            404, {"message": "Models.id 'gemini-3.7-flash' does not exist."}
        )
        with self.assertRaises(ModelUnavailableError) as ctx:
            client.complete(_sample_request())
        self.assertIn("not found", str(ctx.exception).lower())

    def test_server_error_mapping(self) -> None:
        from google.genai import errors as genai_errors

        client = self._client()
        client._client.models.generate_content.side_effect = genai_errors.ServerError(
            503, {"message": "The service is currently unavailable."}
        )
        with self.assertRaises(ModelUnavailableError):
            client.complete(_sample_request())

    def test_unknown_exception_mapping(self) -> None:
        client = self._client()
        client._client.models.generate_content.side_effect = RuntimeError("boom")
        with self.assertRaises(ModelUnavailableError):
            client.complete(_sample_request())

    # -- dispatch -------------------------------------------------------------------

    def test_reason_and_generate_response_dispatch_to_complete(self) -> None:
        client = self._client()
        client._client.models.generate_content.return_value = self._text_response("OK")
        request = _sample_request()
        self.assertEqual(client.reason(request).response_type, RESPONSE_TYPE_FINAL)
        self.assertEqual(
            client.generate_response(request).response_type, RESPONSE_TYPE_FINAL
        )
        self.assertEqual(client._client.models.generate_content.call_count, 2)


# --- F. CLI Integration --------------------------------------------------------


class TestCLIIntegration(unittest.TestCase):
    """F. CLI: evaluator can select Gemini provider."""

    def test_cli_help_includes_provider(self) -> None:
        import sys
        from io import StringIO

        from eval.__main__ import main

        old_argv = sys.argv
        old_stdout = sys.stdout
        sys.argv = ["eval", "--help"]
        sys.stdout = StringIO()
        try:
            main()
        except SystemExit:
            pass
        output = sys.stdout.getvalue()
        sys.argv = old_argv
        sys.stdout = old_stdout

        self.assertIn("--provider", output)
        self.assertIn("ollama", output)
        self.assertIn("gemini", output)

if __name__ == "__main__":
    unittest.main()