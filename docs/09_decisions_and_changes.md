# Engineering Decision Log

## 1. Purpose

This living log records important architectural, technical, data, agent, testing, deployment, operations, and scope decisions for the Personal Finance Agent.

Each record preserves the reasoning behind a decision so later changes can be understood rather than appearing arbitrary. The log should be updated when a significant decision is made, changed, or superseded. It should reference the detailed project document instead of duplicating it.

## 2. Decision Status

- **DECIDED** - Decision has been made and is currently accepted.
- **PROPOSED** - A possible decision is being considered but is not final.
- **SUPERSEDED** - An earlier decision was replaced by a later decision.
- **REVISIT** - The decision remains valid but should be reconsidered later.

## 3. Decision Record Format

Each decision record should contain:

- **Decision ID:** Stable identifier such as `DEC-001`.
- **Date:** Decision date, or `TBD` when unknown.
- **Area:** Scope, architecture, data, agent, implementation, testing, deployment, or operations.
- **Status:** One of the statuses above.
- **Decision:** The accepted choice or boundary.
- **Context / Problem:** Why the decision was needed.
- **Alternatives Considered:** Relevant alternatives, without reconstructing every design discussion.
- **Rationale:** Why the decision was selected.
- **Consequences:** Expected benefits, constraints, and follow-up work.
- **Related Documentation:** Documents that define the decision in more detail.

## 4. Initial Project Decisions

### DEC-001 - Project Focus

- **Date:** TBD
- **Area:** Scope
- **Status:** DECIDED
- **Decision:** Focus the project on personal transaction and spending analysis rather than tax, investment, banking, payments, credit, or other financial services.
- **Context / Problem:** The project needs a focused initial problem domain.
- **Alternatives Considered:** Broader personal-finance functionality.
- **Rationale:** Spending analysis is the established initial scope and supports a manageable investigation of grounded agentic behavior.
- **Consequences:** Out-of-scope financial domains are not MVP requirements.
- **Related Documentation:** `01_problem_and_objectives.md`, `02_requirements.md`

### DEC-002 - Agent Role

- **Date:** TBD
- **Area:** Agent
- **Status:** DECIDED
- **Decision:** The system uses an interpretation and analysis agent that understands user questions, determines required analysis, selects analytical capabilities, interprets results, verifies important results, and provides grounded explanations.
- **Context / Problem:** Static summaries alone do not address context-dependent spending questions.
- **Alternatives Considered:** A fixed reporting/dashboard system; a single conversational response without explicit analysis.
- **Rationale:** The agent is being investigated for flexible, context-dependent analysis while deterministic capabilities handle calculations.
- **Consequences:** Agent state, planning, actions, observations, verification, and response behavior must be testable.
- **Related Documentation:** `03_system_design.md`, `04_agent_design.md`

### DEC-003 - Deterministic Computation vs. LLM Reasoning

- **Date:** TBD
- **Area:** Architecture / Agent
- **Status:** DECIDED
- **Decision:** Use deterministic programmatic capabilities for arithmetic, filtering, aggregation, period calculations, and similar data processing where appropriate. Use intelligent reasoning primarily for request understanding, planning, interpretation, explanation, and conversation.
- **Context / Problem:** Free-form reasoning is not the preferred source of truth for numerical calculations.
- **Alternatives Considered:** LLM-only processing; routing all work through one mechanism.
- **Rationale:** Deterministic operations are easier to test, verify, and trace.
- **Consequences:** The agent must invoke analytical capabilities and must not silently recreate their numerical results.
- **Related Documentation:** `03_system_design.md`, `04_agent_design.md`, `06_implementation.md`

### DEC-004 - Verification as a First-Class Concern

- **Date:** TBD
- **Area:** Architecture / Testing
- **Status:** DECIDED
- **Decision:** Important analytical results must be validated and verified before being presented as reliable user-facing conclusions.
- **Context / Problem:** A returned value or fluent response is not sufficient evidence of correctness.
- **Alternatives Considered:** Trusting analytical output or generated responses without a separate verification path.
- **Rationale:** Verification is required for numerical correctness, groundedness, and safe failure behavior.
- **Consequences:** Verification has its own logical responsibility, implementation checks, and tests.
- **Related Documentation:** `02_requirements.md`, `03_system_design.md`, `06_implementation.md`, `07_testing_and_evaluation.md`

### DEC-005 - Evidence-Grounded Insights

- **Date:** TBD
- **Area:** Agent / Data
- **Status:** DECIDED
- **Decision:** Responses must distinguish computed facts, observations supported by transaction evidence, and interpretations or hypotheses. Unsupported assumptions must not be presented as facts.
- **Context / Problem:** Transaction data can support observations without establishing user motives or causes.
- **Alternatives Considered:** Free-form explanations without evidence or uncertainty boundaries.
- **Rationale:** Groundedness and traceability are core success criteria.
- **Consequences:** Analytical results need scope and evidence references, and response claims require grounding checks.
- **Related Documentation:** `04_agent_design.md`, `05_data_design.md`, `07_testing_and_evaluation.md`

### DEC-006 - Start Simple

- **Date:** TBD
- **Area:** Architecture / Implementation
- **Status:** DECIDED
- **Decision:** Keep the initial implementation intentionally simple. Do not introduce multi-agent architecture, databases, RAG, vector databases, Docker, complex orchestration frameworks, or production-scale infrastructure unless a later requirement provides a clear reason.
- **Context / Problem:** Premature infrastructure would obscure the core learning and evaluation goals.
- **Alternatives Considered:** Building future infrastructure during the MVP.
- **Rationale:** The project philosophy is to build a working vertical slice and add complexity only when justified.
- **Consequences:** The MVP favors one local modular application, in-memory state, local/sample data, deterministic tools, and simple observability.
- **Related Documentation:** `01_problem_and_objectives.md`, `03_system_design.md`, `06_implementation.md`, `08_deployment_and_operations.md`

### DEC-007 - Documentation as an Engineering Artifact

- **Date:** TBD
- **Area:** Process
- **Status:** DECIDED
- **Decision:** Maintain problem, requirements, design, implementation, testing, operations, and decision documentation throughout development.
- **Context / Problem:** Important reasoning should remain visible as the system evolves.
- **Alternatives Considered:** Documenting decisions only after implementation.
- **Rationale:** The project treats documentation as part of the engineering record.
- **Consequences:** Significant changes should update the relevant document and this log.
- **Related Documentation:** `01_problem_and_objectives.md` through `08_deployment_and_operations.md`

### DEC-008 - Scope Boundary

- **Date:** TBD
- **Area:** Safety / Scope
- **Status:** DECIDED
- **Decision:** The system does not perform banking operations, payments or transfers, tax filing or advice, investment management, loan or credit decisions, financial-product recommendations, automated movement of money, or autonomous financial decisions.
- **Context / Problem:** The initial system is for analysis and insight, not financial action or regulated advice.
- **Alternatives Considered:** Acting on user finances or expanding into broader financial services.
- **Rationale:** These boundaries are explicit in the initial requirements and scope.
- **Consequences:** Such requests must be declined, bounded, or identified as unsupported.
- **Related Documentation:** `01_problem_and_objectives.md`, `02_requirements.md`, `04_agent_design.md`

### DEC-009 - Evaluation-Driven Development

- **Date:** TBD
- **Area:** Testing / Evaluation
- **Status:** DECIDED
- **Decision:** Testing and evaluation are core engineering activities. Evaluation covers software correctness and agent quality, including analytical correctness, agent behavior, groundedness, fabrication avoidance, tool use, verification, conversation, and failure recovery.
- **Context / Problem:** A successful demo does not establish reliability.
- **Alternatives Considered:** Informal demonstration or final-response inspection alone.
- **Rationale:** The project must produce evidence that it satisfies its requirements.
- **Consequences:** Deterministic tests, evaluation cases, trajectory inspection, regression checks, and failure analysis are part of the lifecycle.
- **Related Documentation:** `06_implementation.md`, `07_testing_and_evaluation.md`

### DEC-010 - Extensible Architecture

- **Date:** TBD
- **Area:** Architecture
- **Status:** DECIDED
- **Decision:** Keep the initial architecture simple and understandable while preserving clean boundaries for future analytical capabilities, richer interfaces, persistent storage, external integrations, deployment infrastructure, and additional agents.
- **Context / Problem:** The MVP should not implement speculative complexity but should avoid making future change unnecessarily difficult.
- **Alternatives Considered:** A fixed architecture with no extension boundaries; premature implementation of future infrastructure.
- **Rationale:** Logical boundaries support future evolution without requiring those capabilities now.
- **Consequences:** Future additions must be justified by requirements and fit the established data, agent, analysis, verification, and observability boundaries.
- **Related Documentation:** `03_system_design.md`, `05_data_design.md`, `06_implementation.md`, `08_deployment_and_operations.md`

### DEC-011 - Deterministic Foundation Slice Before Any Agent Code

- **Date:** 2026-08-09
- **Area:** Implementation / Scope
- **Status:** DECIDED
- **Decision:** The first implementation slice is a pure standard-library deterministic foundation: canonical transaction model, CSV loading and validation, normalization, five baseline analytical capabilities, deterministic verification, and `unittest` coverage. No LLM, agent framework, database, API, UI, or container is part of this slice.
- **Context / Problem:** The agent layer needs reliable tools and structured results to reason over; building reasoning before verified deterministic capabilities would violate the established "deterministic computation for deterministic tasks" and "start simple" principles.
- **Alternatives Considered:** Starting with an LLM-driven prototype; adopting an agent framework or data-processing library for the first slice.
- **Rationale:** A small, fully tested deterministic core can be verified independently and later exposed to the agent as tools without redesign.
- **Consequences:** `tools.py`, `agent.py`, `responses.py`, `config.py`, and `observability.py` remain unimplemented until their slices; the foundation must keep its module boundaries stable as the agent layer arrives.
- **Related Documentation:** `06_implementation.md` (sections 3, 4, 19, 22), `04_agent_design.md`

### DEC-012 - Money and Canonical Transaction Semantics

- **Date:** 2026-08-09
- **Area:** Data
- **Status:** DECIDED
- **Decision:** Monetary amounts are `Decimal` values stored as absolute magnitude with `direction` as a separate `Direction` `StrEnum` (`expense`, `income`, `transfer`, `refund`, `unresolved`); dates are `datetime.date`; the canonical transaction and all analytical results are frozen dataclasses; percentage values are quantized with `ROUND_HALF_UP`; aggregation never mixes currencies and returns an explicit error status when a period spans multiple currencies.
- **Context / Problem:** Binary floating-point arithmetic is inappropriate for money, and sign-encoded amounts make spending rules ambiguous.
- **Alternatives Considered:** Signed float or integer-cent amounts; plain dictionaries as analytical results.
- **Rationale:** Matches the data design's amount/direction separation, keeps arithmetic exact and auditable, and gives results explicit types and evidence.
- **Consequences:** Spending is defined by direction filters (default `expense` only) rather than by amount sign; every analytical result carries an explicit currency and status.
- **Related Documentation:** `05_data_design.md`, `06_implementation.md` (section 10)

### DEC-013 - Verification by Independent Deterministic Recomputation

- **Date:** 2026-08-09
- **Area:** Testing / Verification
- **Status:** DECIDED
- **Decision:** Verification re-derives analytical results with independent deterministic logic and compares them to the claimed results, returning a structured verdict (`passed`, `failed`, or `inconclusive`) with per-check diagnostics; no LLM is involved.
- **Context / Problem:** A result checked by the same code path that produced it cannot catch implementation errors, and a future agent must distinguish "verified", "wrong", and "cannot tell".
- **Alternatives Considered:** LLM-based self-checking; verifying only by re-running the same analytics functions.
- **Rationale:** Independent recomputation detects tampering, inconsistent evidence references, and reconciliation failures deterministically and is fully unit-testable.
- **Consequences:** New analytical capabilities should ship with matching verification functions and failure-path tests; verification results are structured for later agent consumption.
- **Related Documentation:** `06_implementation.md` (section 16), `07_testing_and_evaluation.md`

### DEC-014 - Committed Synthetic Sample Data

- **Date:** 2026-08-09
- **Area:** Data / Privacy
- **Status:** DECIDED
- **Decision:** Development uses a committed, clearly synthetic CSV dataset (`data/sample/transactions.csv`) generated by `synthetic.py`, covering August and September with everyday and a few larger transactions; no real personal financial data is committed.
- **Context / Problem:** Deterministic tests and month-to-month analysis need stable, varied, privacy-safe data.
- **Alternatives Considered:** Generating data only inside tests; using anonymized real data.
- **Rationale:** A stable committed fixture makes analytics, verification, and future evaluation reproducible; generation code keeps the dataset auditable and regenerable.
- **Consequences:** The dataset must remain clearly synthetic; real transaction data must never be committed (see `.gitignore` and `06_implementation.md` section 20).
- **Related Documentation:** `05_data_design.md`, `06_implementation.md` (section 10), `08_deployment_and_operations.md`

### DEC-015 - Deterministic Runtime Scaffold Before Any LLM

- **Date:** 2026-08-09
- **Area:** Agent / Implementation
- **Status:** DECIDED
- **Decision:** The initial agent runtime is a deterministic scaffold implementing the explicit lifecycle (Understand → Plan → Execute → Observe → Validate → Update State → Replan → Verify → Respond) without any LLM. Request understanding uses transparent keyword matching; planning uses deterministic action selection; response generation reads only from verified structured evidence.
- **Context / Problem:** Building reasoning before establishing the runtime lifecycle and interfaces would risk redesigning the entire system when an LLM is introduced.
- **Alternatives Considered:** Starting with an LLM-driven prototype; using an agent framework.
- **Rationale:** A deterministic runtime scaffold makes every lifecycle stage, state field, and trajectory step explicit and testable; a future LLM can replace the deterministic understanding/planning modules without redesigning the runtime loop, tool interface, or response generator.
- **Consequences:** The runtime must keep its module boundaries stable; the understanding and planning boundaries must remain provider-neutral.
- **Related Documentation:** `04_agent_design.md` (sections 6-12), `06_implementation.md` (sections 6, 7, 22)
### DEC-016 - Explicit Agent State as a Single Inspectable Value

- **Date:** 2026-08-09
- **Area:** Agent / State
- **Status:** DECIDED
- **Decision:** Agent state is a single mutable dataclass (`AgentState`) that records the original request, interpreted intent, plan, pending/completed actions, observations, verification records, errors, assumptions, an append-only trajectory (each entry tagged with a lifecycle stage and UTC timestamp), and the final response. No global mutable state: each request constructs a fresh `AgentState` mutated only through the runtime loop.
- **Context / Problem:** Evaluation needs to inspect not just the final answer but whether the agent took the correct actions to reach it; log-only records are insufficient.
- **Alternatives Considered:** Log-based reconstruction; distributed state across modules.
- **Rationale:** A single verbose state object makes every stage inspectable after execution and supports future trajectory-based evaluation.
- **Consequences:** `AgentState` is intentionally large; it must remain serializable-friendly (plain dataclasses/enums/strings).
- **Related Documentation:** `04_agent_design.md` (section 8), `06_implementation.md` (section 7)

### DEC-017 - Tool/Action Interface Wrapping Analytical Capabilities

- **Date:** 2026-08-09
- **Area:** Agent / Tools
- **Status:** DECIDED
- **Decision:** The agent runtime never calls analytical functions directly. Instead it invokes them through a controlled tool/action interface (`runtime/tools.py`) that dispatches by tool name to the matching capability in `analytics.py`. Each tool has a clear name, a validated input contract (Period + transaction sequence + optional currency), and a deterministic output structure (an analytical result dataclass). The five initial tools map 1:1 to the five analytical capabilities.
- **Context / Problem:** Embedding calculations in the reasoning path would make the runtime untestable and tightly coupled to analytics internals.
- **Alternatives Considered:** Calling analytics directly from the agent; embedding logic in the planner.
- **Rationale:** A dispatch boundary keeps the runtime independent of analytics implementations and makes tool selection observable in the trajectory.
- **Consequences:** Adding a new analytical capability requires registering a corresponding tool; tool contracts must remain stable.
- **Related Documentation:** `06_implementation.md` (sections 5, 6.1)

### DEC-018 - Bounded Replanning Without Open-Ended Loops

- **Date:** 2026-08-09
- **Area:** Agent / Replanning
- **Status:** DECIDED
- **Decision:** Replanning is bounded: after executing an action, the runtime inspects observations and decides whether follow-up actions are needed. For the spending-change explanation intent, after observing a meaningful spending increase, the runtime ensures category and merchant analyses are planned for the later period. No open-ended loop is introduced.
- **Context / Problem:** The project needs to demonstrate iterative agent behavior without introducing unbounded or unpredictable loops.
- **Alternatives Considered:** Open-ended replanning loops; multi-agent collaboration.
- **Rationale:** Bounded follow-up keeps execution deterministic, inspectable, and testable while still demonstrating the core replanning concept.
- **Consequences:** Replanning only applies to intents that need follow-up; simple intents execute a single action and respond.
- **Related Documentation:** `04_agent_design.md` (section 10), `06_implementation.md` (section 6.1)

### DEC-019 - Provider-Neutral LLM Abstraction Before Provider Selection

- **Date:** 2026-08-09
- **Area:** Agent / LLM
- **Status:** DECIDED
- **Decision:** Implement the provider-neutral LLM abstraction (package `llm/`) before selecting any provider: the `LLMClient` interface (`client.py`), structured provider-neutral response types (`types.py`: `ToolCall`, `ModelResponse`, `LLMRequest`), model-facing tool definitions (`tool_definitions.py`), a typed error vocabulary (`errors.py`), and a deterministic scripted `FakeLLMClient` (`fake.py`). The Agent Runtime exposes an injectable `llm_client` boundary (`run(..., llm_client=...)` and `Agent(transactions, llm_client=...)`) that records the model identity on `AgentState` without changing the deterministic lifecycle. No SDK, credentials, prompt, or model call is introduced.
- **Context / Problem:** The runtime must not depend on any provider SDK, and the deterministic system must keep working while the model-powered slice is designed.
- **Alternatives Considered:** Selecting a provider first; embedding model logic in the `Agent` class; adding LangChain/LangGraph for abstraction.
- **Rationale:** A provider-neutral interface plus deterministic fake keeps all existing tests deterministic, lets defensive behavior be tested, and preserves the design's provider-neutral boundary (DEC-015, `docs/10_llm_integration_design.md` section 16).
- **Consequences:** The LLM proposes, the runtime validates/executes/verifies. Full model-powered execution is the next slice and is not implemented here.
- **Related Documentation:** `docs/10_llm_integration_design.md` (sections 7, 16), `docs/06_implementation.md` (sections 4, 5, Slice 5)

### DEC-020 - Local LLM Experiment: Ollama + Qwen3 4B

- **Date:** 2026-08-09
- **Area:** Agent / LLM / Local Inference
- **Status:** EXPERIMENTAL — not a permanent commitment
- **Decision:** Investigate Ollama running Qwen3 4B locally as the first experimental LLM backend for the Personal Finance Agent. This is explicitly an experiment: neither Ollama nor Qwen3 4B is a permanent architectural commitment. The provider-neutral ``LLMClient`` remains the boundary; Ollama/Qwen3 is one implementation behind that boundary. No Ollama SDK, model download, API call, or inference code is introduced in this documentation phase.
- **Context / Problem:** Before committing to a paid hosted API, the project wants to evaluate local inference for cost-free experimentation, privacy/data-locality, unrestricted iteration, and learning. Qwen3 4B is small enough to investigate on the target hardware (Apple Silicon M2, 8 GB unified memory) while still offering modern reasoning/instruction-following capabilities. Tool-calling and structured-output suitability must be evaluated empirically; model quality and resource usage are TBD until measured.
- **Alternatives Considered:** Hosted frontier API (deferred — introduces cost and external data transmission); larger local model (riskier on 8 GB hardware — consider after initial feasibility is established); smaller local model (less reasoning capacity); different local runtime (Ollama chosen initially for workflow simplicity).
- **Rationale:** Local inference lets us learn agent engineering against a real model without API costs or rate limits. Qwen3 4B is a reasonable first feasibility probe. The ``LLMClient`` boundary protects the agent from provider/runtime lock-in, so a failed experiment does not invalidate the architecture (DEC-015, DEC-019).
- **Consequences:** The experiment may conclude that Qwen3 4B is adequate, that a different local model/runtime is needed, or that a hosted model is materially better. The agent runtime, tools, and verification architecture remain unchanged regardless of the outcome. All evaluation cases, success criteria, and failure criteria are defined in `docs/11_local_llm_integration.md` before implementation begins.
- **Related Documentation:** `docs/10_llm_integration_design.md` (sections 16–26), `docs/11_local_llm_integration.md` (all sections)

### DEC-021 - Provisional Local Model Selection: Qwen3 1.7B

- **Date:** 2026-08-09
- **Area:** Local Inference / Model Selection
- **Status:** PROVISIONAL
- **Decision:** Qwen3 1.7B is provisionally selected as the first local model for MVP integration through the provider-neutral `LLMClient`. Ollama is the initial experimental inference runtime. This is a provisional implementation choice, not a permanent model selection.
- **Context / Problem:** Initial feasibility experiments compared Qwen3 1.7B and Qwen3 4B on the M2/8 GB development machine (see "Local LLM Experiment Results" in `docs/11_local_llm_integration.md`).
- **Alternatives Considered:** Qwen3 4B (stronger reasoning/grounding but substantially higher latency — approximately 40 seconds for simple tool-calling tasks and approximately 87 seconds for the tested grounded response); other local models; larger local model; hosted model.
- **Rationale:** Qwen3 4B demonstrated stronger reasoning and grounding behavior but showed substantially higher latency. Qwen3 1.7B demonstrated acceptable behavior on the tested cases with substantially lower latency (approximately 4–12 seconds on several agent-oriented tests). Tool calling works when contracts are explicit. Deterministic runtime safeguards compensate for known weaknesses.
- **Important qualification:** Qwen3 1.7B demonstrated sensitivity to tool-contract clarity and produced incorrect tool-argument ordering under weaker instructions. Therefore runtime-side validation, deterministic tools, and independent verification remain mandatory.
- **Consequences:** First Ollama-backed `LLMClient` implementation will target Qwen3 1.7B. Tool definitions must be explicit. Runtime validation remains authoritative. Qwen3 4B remains a benchmark/reference model. Model selection can be revisited after integration-level evaluation.
- **Related Documentation:** `docs/10_llm_integration_design.md`, `docs/11_local_llm_integration.md`, `docs/06_implementation.md`, `docs/07_testing_and_evaluation.md`

### DEC-022 - Ollama-Backed LLM Provider Adapter

- **Date:** 2026-08-09
- **Area:** Agent / LLM / Implementation
- **Status:** DECIDED
- **Decision:** Implement the first concrete `LLMClient` as `OllamaLLMClient` in `src/personal_finance_agent/llm/ollama.py`, adapting the provider-neutral interface to Ollama's local HTTP API (`POST /api/chat`). The adapter uses stdlib HTTP only (`urllib.request`, `json`, `socket`); no SDK dependency. It is non-streaming initially (`stream: false`). Model, base URL, timeout, and generation options are configurable. Provider/transport failures are mapped to the existing provider-neutral error hierarchy. JSON format is request-dependent rather than unconditional. The adapter remains behind the provider-neutral `LLMClient`; the deterministic runtime remains the control boundary.
- **Context / Problem:** The provider-neutral `LLMClient` abstraction (DEC-019) is complete but had no real provider implementation. To run the agent against a real model, a concrete adapter is needed. Ollama was chosen as the first experimental runtime (DEC-020) and Qwen3 1.7B as the provisional first model (DEC-021).
- **Alternatives Considered:** Using the official Ollama Python SDK (rejected — adds a dependency for no functional benefit; stdlib HTTP is sufficient for the initial non-streaming use case); streaming support (deferred — adds complexity not needed for the initial trajectory); unconditional JSON format (rejected — couples the adapter to JSON mode unnecessarily; tool calls use Ollama's native `tools` mechanism).
- **Rationale:** A stdlib-only adapter keeps the project dependency-light while making the `LLMClient` abstraction executable against a real model. Keeping it behind the provider-neutral interface preserves the ability to swap providers later. Non-streaming simplifies the initial implementation. Configurable model/URL/timeout allow experimentation without code changes.
- **Consequences:** The agent can now be run against a real local model once Ollama is installed and the model is pulled. The adapter does not execute tools, calculate results, or bypass verification — those responsibilities remain with the deterministic runtime. Future providers can be added as additional `LLMClient` implementations without touching the runtime.
- **Related Documentation:** `docs/10_llm_integration_design.md` (sections 7, 16), `docs/11_local_llm_integration.md`, `docs/06_implementation.md` (Slice 6)

### DEC-023 - LLM-Driven Agent Execution Loop

- **Date:** 2026-08-09
- **Area:** Agent Runtime / LLM Integration
- **Status:** PROPOSED (provisional/experimental — implementation complete 2026-09-11, awaiting review)
- **Decision:** Implement a bounded LLM-driven execution loop (`runtime/llm_loop.py`) that uses the provider-neutral `LLMClient` as a decision/reasoning subroutine within the existing deterministic runtime control flow. The loop calls `LLMClient.complete(LLMRequest)` to obtain either a tool-call proposal or a final response, validates every proposal through `validate_model_response` and `validate_llm_tool_call`, executes approved tools via the existing `tools.execute_tool`, verifies results through the existing `checks.verify_for`, updates `AgentState`, and repeats until answered, clarified, failed, or bounded. A deterministic grounding gate cross-checks monetary figures in a final-response draft against verified observations before accepting it; failures fall back to the deterministic `response.py` renderer. The existing `run()` and deterministic lifecycle remain unchanged and default; the LLM loop is opt-in (`run_llm_loop(request, transactions, llm_client, config)`). Bounds are `max_model_steps=6`, `max_tool_calls=4`, `max_consecutive_repeats=2`, `retry_invalid=1`. The first use case is the spending-change explanation ("Why did my September spending increase?").
- **Context / Problem:** The provider-neutral `LLMClient` and the deterministic runtime both exist independently. They must be connected so the LLM can guide planning, tool selection, and interpretation, while the deterministic runtime retains control of execution, validation, verification, state, and termination.
- **Alternatives Considered:** Integrating the model at the understanding layer only (keeps runtime deterministic but limits benefit); integrating at response generation only (limits reasoning); letting the LLM bypass verification (rejected — violates DEC-004 and DEC-013); adding an agent framework such as LangGraph (rejected — violates DEC-019 and minimalism principles).
- **Rationale:** The existing architecture — `AgentState`, trajectory, `tools.execute_tool`, `checks.verify_for`, `validate_model_response`, injectable `LLMClient`, `FakeLLMClient` — already provides every primitive the loop needs. A single focused module `runtime/llm_loop.py` can wire them together behind one opt-in entry point, leaving `run()` untouched and all 156 tests passing. Deterministic authority, independent verification, provider neutrality, and a provider-neutral interface are all preserved.
- **Consequences:** The agent can execute an LLM-driven trajectory while deterministic tools remain authoritative for computation, verification is independent of the model, and the runtime remains the control boundary. The loop is fully unit-testable with `FakeLLMClient` (no Ollama required); live Qwen3 tests live separately under `tests/integration/` and are skipped unless Ollama is reachable. The `LLMClient` boundary remains available for alternative providers.
- **Related Documentation:** `docs/10_llm_integration_design.md` (sections 1-3, 5, 9-11, 13), `docs/11_local_llm_integration.md`, `docs/06_implementation.md` (Slice 7), `docs/07_testing_and_evaluation.md`

> **Implementation note (2026-09-11, provisional/experimental — awaiting review, DEC-023 stays PROPOSED):** implementation complete in `runtime/llm_loop.py`. Public API: `run_llm_loop`, `build_llm_request`, `summarise_observation_for_llm`, `validate_llm_tool_call` (structural -> contract -> semantic), `grounding_gate`, `LLMLoopConfig` (max_model_steps=6, max_tool_calls=4, max_consecutive_repeats=2 on identical tool+args, retry_invalid=1 with inner same-step retry loop), `LLMTerminationReason`, `GroundingResult`. Reversed `period_comparison` periods REJECTED at semantic validation (not normalized; order defines `absolute_difference = total_b - total_a`); model `YYYY-MM`/`(year, month)` args coerced to `Period` before execution, with booleans rejected (Python `True`/`False` are `int` subclasses and must not be treated as `1`/`0`). Hybrid pending-actions: matching planned action consumed by tool name after each model call (no duplicates); remainder gap-filled via execute -> observe -> verify with budget checks (no validation bypass — the plan is deterministic — no unverified observations, failed gap-fill recorded as error observation). Grounding is currency-anchored figure matching only (bare years/counts ignored); correct-number/wrong-explanation may pass by design. `LLMRequest` frozen: retries rebuild the request; `FakeLLMClient`-raised malformed output is retryable, other `LLMError`s -> `model_error` (`ResponseSequenceExhaustedError` mid-retry -> `max_retries_invalid`). Evidence: `tests/test_llm_loop.py` 35/35 passing (FakeLLMClient), full suite 210/210 passing; live Ollama `qwen3:1.7b` "Why did my spending increase in September?" re-verified 2026-09-11 with two grounded `response_complete` runs (2 model calls + 2 verified tools each, ~16s/~43s, no retries, no invented figures; run A via `noteworthy_transactions`+`period_comparison`, run B via `spending_summary`+`period_comparison`); an earlier session run additionally exercised the budget-bound path (`budget_tool_calls` after one reversed-period rejection + gap-fill, deterministic fallback). See `docs/11_local_llm_integration.md` Experiment 6. Known limitations: repeat key per-(tool, coerced-args) with cross-arg reset; name-only gap-fill matching (accepted MVP tradeoff); live-model runs non-deterministic (budgets + fallback bound it).

### DEC-024 - Finalized Evaluation Specification (Provisional)

- **Date:** 2026-09-11
- **Area:** Testing / Evaluation
- **Status:** PROPOSED (provisional — specification finalized; runner built 2026-09-12, see DEC-025; LLM-mode runs performed locally, results not committed)
- **Decision:** Finalize the evaluation specification into a machine-readable case set under `eval/`: `ground_truth.json` (deterministic ground truth), `datasets.json` (Dataset A baseline; Dataset B planned/deferred), `cases_core.json` (primary benchmark EVAL-001..020), `cases_robust.json` (robustness/edge EVAL-021..028), and a consolidated `cases.json` (28 cases). Adopt a two-suite structure — a primary core benchmark (20 cases) evaluated separately from a robustness/edge suite (8 cases) — so error-path stress tests do not distort the primary research score. Define a preliminary 10-dimension scoring rubric, a valid-trajectory definition (for multi-step cases, required fact-establishing coverage plus optional supporting coverage, not one exact sequence), automated vs. human evaluation boundaries, and an expected report structure (core score, robustness score, overall score, category-level scores). Keep DEC-023 PROPOSED/PROVISIONAL/EXPERIMENTAL.
- **Context / Problem:** Earlier evaluation design (docs/07 sections 17-24) was purpose-setting and left the dataset, case set, metrics, and hierarchy TBD. A concrete, implementation-grounded specification was needed to unambiguously define what an evaluation runner executes before any runner is built or live model evaluation is run. A prior draft had described "20 core cases" plus "8 additional edge cases" without making the two suites explicit (the "20 vs 28" inconsistency).
- **Alternatives Considered:** Using a single undifferentiated 28-case set (rejected — mixes the primary benchmark with error-path tests, making the headline score ambiguous); deleting cases to force exactly 20 (rejected — useful robustness cases would be lost); selecting an external evaluation framework (rejected — no current dependency or infrastructure need).
- **Rationale:** Splitting into a primary core benchmark and a separate robustness suite keeps the headline research metric clean while preserving error-handling coverage. Ground truth is generated from the deterministic analytics module (not an LLM), so numerical facts are reproducible. Machine-readable JSON artifacts can feed a future runner without an external framework or dependency.
- **Consequences:** The next task can build a runner that executes EVAL-001..028 to produce core, robustness, overall, and category-level scores. Grounding and ambiguity limitations are documented as known limitations (the MVP monetary-figure gate does not verify explanation quality; keyword-based understanding does not map "food" to "Dining"). Dataset B, adversarial cases, and semantic-claim grounding remain future extensions excluded from the initial runner's required scope.
- **Related Documentation:** `docs/07_testing_and_evaluation.md` (section 34 and 17-24), `eval/ground_truth.json`, `eval/datasets.json`, `eval/cases_core.json`, `eval/cases_robust.json`, `eval/cases.json`

### DEC-025 - Evaluation Runner Boundary

- **Date:** 2026-09-12 (record moved from the top of this file into sequence on 2026-12-26; content unchanged)
- **Area:** Testing / Evaluation
- **Status:** DECIDED
- **Decision:** Keep evaluation loading, scoring, aggregation, result storage, and human-review classification in `eval/`; inspect only observable `AgentState` data and reuse the runtime monetary `grounding_gate` for the automated MVP grounding check.
- **Context / Problem:** The finalized 28-case specification needs a reproducible baseline without changing DEC-023 or requiring a live model.
- **Alternatives Considered:** Embedding benchmark logic in the runtime; using a second LLM judge; adding a database or external evaluation service.
- **Rationale:** A standard-library harness is deterministic, traceable, and preserves the production architecture. Numeric checks use deterministic ground truth, while semantic claims remain reviewable.
- **Consequences:** Deterministic and injected-LLM runs share result structures. Qualitative explanation, tone, and trajectory judgments remain human review. Reports include optional Git/timestamp traceability without making Git mandatory. Efficiency thresholds remain intentionally open. DEC-023 status is unchanged.
- **Related Documentation:** `07_testing_and_evaluation.md`, `eval/runner.py`

### DEC-026 - Gemini Provider Adapter as an Optional Extra

- **Date:** 2026-12-26 (adapter added 2026-09-15)
- **Area:** LLM Integration
- **Status:** PROPOSED (experimental — second adapter alongside Ollama; DEC-021 local model selection unchanged)
- **Decision:** Keep `GeminiLLMClient` (`llm/gemini.py`, built on `google-genai`) behind the provider-neutral `LLMClient`, and ship `google-genai` as the optional `gemini` extra rather than a core dependency. The SDK is imported lazily, so the package, deterministic agent, Ollama adapter, and CLI run on the standard library alone. Provider construction is shared through `llm/factory.py` (`create_llm_client`, `DEFAULT_MODELS`). HTTP timeouts are passed to the SDK in milliseconds.
- **Context / Problem:** The adapter had been added with `google-genai` as a hard dependency, contradicting the stdlib-only core, and the timeout-unit fix left three unit tests asserting seconds.
- **Alternatives Considered:** Keeping `google-genai` mandatory (rejected: every install pays for one optional provider); a raw HTTP adapter like Ollama's (possible later; the SDK handles auth and retries today).
- **Rationale:** Preserves DEC-019's provider neutrality and the dependency-light core while keeping a hosted model available for comparison against local Qwen3.
- **Consequences:** `uv sync` installs the SDK through the `dev` dependency group so adapter unit tests run; without it those tests skip and `--provider gemini` falls back to the deterministic answer with a clear error. Live provider tests run only with `PFA_LIVE_TESTS=1`. When Gemini is used, summaries of the user's transactions leave the machine; the CLI says so on every run.
- **Related Documentation:** `docs/10_llm_integration_design.md`, `src/personal_finance_agent/llm/gemini.py`, `src/personal_finance_agent/llm/factory.py`

### DEC-027 - User-Facing Command Line Interface

- **Date:** 2026-12-26
- **Area:** User Interface
- **Status:** DECIDED (first interface; richer interfaces remain open)
- **Decision:** Provide a stdlib `argparse` CLI (`personal_finance_agent/cli.py`, installed as `personal-finance-agent`, also `python -m personal_finance_agent`) with `ask` (one question), `chat` (interactive), and `check` (validate a CSV, list usable/rejected rows and months covered). The deterministic agent is the default; `--provider ollama|gemini` opts into the DEC-023 loop. `--json` emits a machine-readable result (response, status, tools, verification trust, periods, data summary) and `--trace` shows the lifecycle trajectory. Bad rows are skipped and reported rather than failing the whole file; an unusable file (missing columns, no valid rows) is a clear error. Exit codes: 0 answered or clarified, 1 unusable input or configuration, 3 no verified answer.
- **Context / Problem:** The only entry point was the evaluation CLI; there was no way to run the agent on a user's own data.
- **Alternatives Considered:** A web UI (deferred: no requirement yet and more surface to secure); a notebook (not reusable by other tools).
- **Rationale:** Smallest interface that makes the agent usable on real files while keeping deterministic authority and verification visible. JSON output lets scripts or other agents call it without parsing prose.
- **Consequences:** Users must supply the canonical CSV columns (`data.REQUIRED_COLUMNS`); importing raw bank exports remains open. Bare month names now resolve to the year of the most recent transaction in the loaded data instead of the fixed `DEFAULT_YEAR`.
- **Related Documentation:** `README.md`, `src/personal_finance_agent/cli.py`

### DEC-028 - Understanding and Evaluation Scoring Corrections

- **Date:** 2026-12-26
- **Area:** Agent Runtime / Testing / Evaluation
- **Status:** DECIDED
- **Decision:** (1) Extract month references in the order the user wrote them, with word boundaries; a bare month takes the nearest explicit year after it, else before it, else the data's latest year; a month named twice is kept twice. (2) `period_comparison` plans always put the earlier period first (the DEC-023 convention the LLM path already enforced); a single period is compared with the prior month instead of itself. (3) A single-period intent that also asks about a change ("increase", "drop", ...) is AMBIGUOUS, keeping the recognized intent label. (4) Comparison answers note when one side has no recorded spending, since that usually means missing data, not zero spending. (5) The scorer treats an expected intent of `ambiguous` as satisfied when the agent asked for clarification, skips argument checks when no actions were planned for ambiguous/unsupported cases, and parses percentage facts (`-8.60%`). EVAL-020's required tools were cleared, matching EVAL-011, because an ambiguous outcome runs no tools.
- **Context / Problem:** "Compare my spending between August and September 2025" was planned as September→August and reported a USD 297.47 *increase* when spending fell (EVAL-008; a unit test had pinned the bug). Bare months ignored nearby years and matched inside other words. EVAL-020/024/026 conflicted with the EVAL-011 intent-preservation convention, and percentage facts could never match.
- **Alternatives Considered:** Setting `intent=AMBIGUOUS` for every clarification (rejected: reverses the EVAL-011 fix); rewriting expected intents in the cases (rejected: the cases describe the right outcome, the scorer misread it).
- **Rationale:** Fixes a user-visible wrong answer and makes the automated score reflect agent behavior rather than labeling conventions.
- **Consequences:** Deterministic evaluation (Dataset A, 28 cases): 9 pass, 0 fail, 19 need human review (was 8 / 4 / 16). The remaining reviews are by design (safety tone, explanation quality, edge-case handling).
- **Related Documentation:** `docs/07_testing_and_evaluation.md`, `src/personal_finance_agent/runtime/understanding.py`, `src/personal_finance_agent/runtime/planning.py`, `eval/runner.py`

### DEC-029 - Source-Available Noncommercial License

- **Date:** 2026-12-26
- **Area:** Scope / Distribution
- **Status:** DECIDED
- **Decision:** License the project under PolyForm Noncommercial 1.0.0 (official text, unmodified, with a `Required Notice:` copyright line), declared in `pyproject.toml` as the SPDX expression `PolyForm-Noncommercial-1.0.0`. Commercial use requires a separate license from the author.
- **Context / Problem:** The public repository had no license (all rights reserved by default, so nobody could legally use it), and the author intends to monetize the agent as a paid skill.
- **Alternatives Considered:** MIT or Apache-2.0 (maximum reach, but anyone could legally resell the code, leaving a paid listing to sell only convenience); proprietary with a private repository (strongest control, but loses public visibility).
- **Rationale:** Keeps the code public and free for personal use, learning, and research, while reserving commercial rights so paid distribution and commercial licensing remain with the author.
- **Consequences:** The project is source-available, not OSI "open source". Third-party contributions would need an agreement allowing commercial relicensing, which is not yet in place. Commits published before this decision carried no license grant.
- **Related Documentation:** `LICENSE`, `README.md`

### DEC-030 - Distribution as a Bundled Agent Skill

- **Date:** 2026-12-26
- **Area:** Distribution / User Interface
- **Status:** DECIDED (first packaging; marketplace listing pending)
- **Decision:** Distribute the agent as a SKILL.md skill built by `scripts/build_skill.py` from `skill/` (instructions and launcher) plus a copy of `src/personal_finance_agent`, the sample data, and `LICENSE`. The launcher (`scripts/pfa.py`) runs the bundled CLI (DEC-027) with Python 3.12+ or `uv`, and needs no installation or network access. `SKILL.md` instructs the host agent to: run `check` before answering; report only figures present in the tool's JSON output; relay clarifications rather than choose an interpretation; convert bank exports into a new file with explicit direction mapping and transfer handling, confirmed with the user; and keep data local (Gemini only on explicit request).
- **Context / Problem:** A marketplace (Agensi) invited listing the project as a skill. Buyers' agents need a self-contained, private way to run it.
- **Alternatives Considered:** Installing from GitHub at runtime (needs network and a public repo); relying on a marketplace's hosted tools (sends personal financial data to a third party, contrary to the local-first design).
- **Rationale:** The deterministic core is stdlib-only, so bundling is small (~270 KB unpacked) and keeps the verification guarantees intact inside the buyer's agent. The host agent adds what the CLI lacks, namely flexible bank-export conversion, under explicit rules.
- **Consequences:** The skill zip must be rebuilt for each release; `tests/test_skill_bundle.py` builds it, unpacks it outside the repository, and runs it in isolated mode. Bank-export conversion quality depends on the host agent following `SKILL.md`; a deterministic importer remains future work.
- **Related Documentation:** `skill/SKILL.md`, `skill/LISTING.md`, `scripts/build_skill.py`, `README.md`

### DEC-031 - Execution Observability, Error Categories, and Central Configuration

- **Date:** 2026-12-26
- **Area:** Observability / Error Handling / Configuration
- **Status:** DECIDED
- **Decision:** Complete Milestone 7 with standard-library facilities only. (1) Each `AgentState` carries an `execution_id`, `execution_mode`, `started_at`, and `duration_ms`. (2) `AgentState.record()` emits every trajectory entry as a structured event on the `personal_finance_agent.events` logger, with safe fields on key stages (intent, periods, planned actions, tool and parameters, verification trust, final status). (3) `observability.track_execution` wraps both `run()` and `run_llm_loop()`: it times the run, emits `execution_started` and `execution_completed` (the summary doubles as per-execution metrics), and converts an escaping exception into an `unexpected` ERROR outcome whose user-facing response carries only a reference id. (4) Errors are recorded as `ErrorRecord(category, message, action)` using the seven categories of `docs/06` section 15, while `errors: list[str]` is kept in sync for compatibility. (5) `config.py` provides `AppConfig` and `load_config`: defaults, overridden by `PFA_*` environment variables, overridden by explicit arguments; the CLI maps its flags onto it and gains `-v` and `--log-file`.
- **Context / Problem:** Milestone 7 (categorized failures, execution identifiers, action and verification events, safe logging) was the only unstarted MVP milestone. Errors were plain strings, so a model failure, a tool failure, and a failed check were indistinguishable, and an unexpected exception crashed the caller.
- **Alternatives Considered:** OpenTelemetry or another tracing platform (rejected: no distributed system to trace, docs/06 section 17); a separate event list parallel to the trajectory (rejected: two sources of truth); a TOML/YAML config file (deferred: environment variables and flags cover local use without a parser dependency).
- **Rationale:** Reusing the trajectory as the event stream gives full lifecycle coverage with one hook. Containing exceptions at the run boundary guarantees an inspectable state for every request (FR-029). Privacy defaults follow docs/08 section 18: request text redacted, no response text, transactions, or secrets in events, and nothing emitted unless the user opts in.
- **Consequences:** Logs are local and retained only where the user points `--log-file`; there is no rotation or aggregation across runs (the evaluation runner aggregates its own runs and now records each case's `execution_id` and error categories). Exception messages from tools may still appear in events. Aggregate figures in trajectory messages (for example grounding notes) are logged when the user enables logging.
- **Related Documentation:** `docs/06_implementation.md` (sections 14, 15, 17; Milestone 7), `docs/08_deployment_and_operations.md` (sections 6, 11, 18), `src/personal_finance_agent/observability.py`, `src/personal_finance_agent/config.py`

### DEC-032 - Statement Import with Self-Reconciliation

- **Date:** 2026-12-26
- **Area:** Data Ingestion
- **Status:** DECIDED (experimental: validated on synthetic statements only)
- **Decision:** Add `statements/` (parse → reconcile → import), which turns PDF or text bank and card statements into canonical transactions and accepts them only when they reconcile exactly against the statement's own printed balances: opening + rows equals every running balance, brought/carried-forward line, the closing balance, and printed totals, to the cent. Row direction comes from sign markers, column position, the statement's sign convention (soft), or the running balance, where unknown rows between two balances are solved by trying every sign combination and accepting only a unique solution. Numeric day/month order is inferred globally (validity, then chronology), or the importer asks. Failures name the page and line and the likely cause (missing, flipped, or duplicated row). `ask`/`chat`/`check` accept a statement via `--csv` only if it reconciles; `import` writes a CSV only if it reconciles, unless `--allow-unreconciled`. `pypdf` (BSD-3-Clause, pure Python) is the optional `pdf` extra and is bundled into the skill with a third-party notice. Synthetic statements are generated by `synthetic_statement.py` (including a stdlib PDF writer) and committed samples are rebuilt by `scripts/make_sample_statements.py`.
- **Context / Problem:** Users have PDF statements, not canonical CSVs, and PDF table extraction is untrustworthy. The agent's guarantees mean nothing if its input is silently wrong. The plan listed richer ingestion as future work (docs/06 section 23).
- **Alternatives Considered:** An LLM reading the PDF (rejected: unverifiable, sends data out, contradicts DEC-003/DEC-004); `pdfplumber` or Camelot table extraction (heavier dependencies; still needs verification); OCR for scans (out of scope); best-effort import with warnings (rejected: wrong data must not reach answers silently, FR-003, DR-015).
- **Rationale:** A statement carries its own checksum. Balance reconciliation turns extraction from "probably right" into "proven complete, or exactly where it breaks", consistent with independent verification (DEC-013). Using the balance to recover directions removes the most common ambiguity in statement layouts without guessing.
- **Consequences:** Only statements with a text layer, two-decimal amounts, and dated rows are supported (see docs/12 section 8). Merchant names and transfer/refund labels are heuristics and are listed for review. Real bank PDFs have not been tested yet; the reconciliation gate is designed so that layouts the parser misreads fail loudly rather than producing wrong data. The skill zip grows to about 560 KB.
- **Related Documentation:** `docs/12_statement_import.md`, `src/personal_finance_agent/statements/`, `scripts/make_sample_statements.py`, `scripts/demo_statement_import.sh`

### DEC-033 - Local Web UI (React + Standard-Library API Server)

- **Date:** 2026-12-26
- **Area:** User Interface
- **Status:** DECIDED
- **Decision:** Add `personal-finance-agent serve`: a standard-library `ThreadingHTTPServer` (`web/server.py`) exposing a small JSON API (health, dataset, sample, upload, month overview, ask) and serving a React 18 + TypeScript + Vite single-page app built from `web/` into `src/personal_finance_agent/web/static/`, which is committed so users need no Node.js. The server reuses the CLI loaders, the agent's `answer()`, and the runtime tools with `verify_for`, so the UI shows exactly what the CLI computes, including per-block verification trust. It binds to 127.0.0.1, rejects foreign `Host` headers and cross-origin POSTs, caps uploads at 20 MB, deletes uploads after parsing, and keeps data in memory only. The UI has no UI framework, chart library, web fonts, or external requests; charts follow the data-viz rules (single validated hue, table views, tooltips, icon-plus-label status).
- **Context / Problem:** Testing the agent as a user needs an interface; the CLI hides the verification evidence that makes the agent trustworthy. The user asked for a neat, creative, professional React UI.
- **Alternatives Considered:** FastAPI/Flask backend (rejected: new runtime dependencies for a single-user local server); a Streamlit/Gradio app (rejected: less control over design and verification display, heavy dependencies); serving the UI from a CDN (rejected: external requests and privacy); not committing the build (rejected: users would need Node.js).
- **Rationale:** The standard-library server keeps the core dependency-free and reuses every existing layer, so the UI cannot drift from the CLI. Showing proof (verified chips, the reconciliation receipt, the proof trail, "Show the work") turns the project's verification guarantees into something a user can see.
- **Consequences:** One user and one in-memory dataset per server; no authentication, so non-local binding prints a warning. The committed build must be rebuilt when `web/` changes (`scripts/build_web.sh`); tests catch a broken build but not a stale one. Frontend behaviour is verified via API tests, strict typechecking, and the DevTools screenshot script rather than a JS test runner.
- **Related Documentation:** `docs/13_web_ui.md`, `web/`, `src/personal_finance_agent/web/`, `scripts/build_web.sh`, `scripts/ui_screenshots.mjs`

### DEC-034 - Tax Engine: Versioned Rule Packs, Exact Computation, Independent Checks

- **Date:** 2026-12-28
- **Area:** Tax
- **Status:** DECIDED
- **Decision:** Add a `tax` package that computes individual income tax from a taxpayer profile and a *rule pack*: one JSON file per jurisdiction and tax year (`tax/packs/`) holding every rate, threshold, cap and deadline, plus the law it implements, the date it was verified, and its sources. Four engines interpret packs: `india` (old and new regimes, HRA, house property, 44AD/44ADA, special-rate capital gains with the basic-exemption shortfall, Chapter VI-A caps, s.87A rebate with marginal relief, surcharge with marginal relief and the 15% cap on gains, cess, s.288A/288B rounding), `us` (Form 1040 order incl. SE tax, QBI, SALT cap phase-down, OBBBA senior and non-itemizer charity deductions, QDCG stacking, CTC/ACTC, NIIT, Additional Medicare), `uk` (rUK bands, allowance taper, savings starting rate and PSA, dividend allowance, band extension for pension/Gift Aid, CGT, Class 1/4 NIC) and `generic` (slabs, capped deductions, tapered offsets, levies, cess) so any other country can be added as data (`PFA_TAX_PACKS`, `TEMPLATE.generic.json`). Packs shipped: IN 2025-26 (1961 Act) and 2026-27 (Income-tax Act, 2025 with new section numbers), US 2025 and 2026, UK 2025-26 and 2026-27, AU 2025-26 and 2026-27. Every computation is re-derived by `verify.py` (quick-deduction slab formula, breakdown continuity, caps, tax identity, ledger, balance) and labelled verified/failed.
- **Context / Problem:** The user wants the agent to handle a chartered accountant's work when people file returns in any country. Tax law changes every year, so hard-coded rates go stale silently; a wrong tax figure is worse than no figure.
- **Alternatives Considered:** Hard-coding rates in Python (rejected: stale silently, unreviewable by non-programmers); an LLM answering tax questions directly (rejected: unverifiable arithmetic and invented rules); one fully generic engine for all countries (rejected: India's rebate/surcharge marginal relief and the UK's income ordering can't be expressed faithfully as flat slabs); a third-party tax-calculation API (rejected: privacy and an external dependency).
- **Rationale:** Rules as dated, sourced data make every figure traceable to a law and a verification date, and let a professional update a year without touching code. Exact `Decimal` arithmetic plus an independent second computation keeps the project's core promise: no number is shown as verified unless it was checked.
- **Consequences:** Packs must be refreshed each budget/finance act; uncertain items (e.g. some 2025 Act section numbers, Finance Act 2026 revised-return window) are marked "verify" in the pack rather than presented as settled. Simplifications are listed in each pack's notes and surfaced as warnings on the computation (e.g. US state tax, AMT, Scottish rates, agricultural-income partial integration are not modelled). Outputs are estimates for preparation and review, carried with a disclaimer.
- **Related Documentation:** `docs/14_tax_assistant.md`, `src/personal_finance_agent/tax/`, `tests/test_tax_engine.py`

### DEC-035 - Tax Reading of Bank Data and Third-Party Statement Matching

- **Date:** 2026-12-28
- **Area:** Tax
- **Status:** DECIDED
- **Decision:** Tag bank transactions with tax meanings using ordered, transparent rules (`tax/classify.py`) with high/medium confidence; fold only high-confidence tags into the profile (`tax/derive.py`) and only where the profile is silent, recording transaction ids as evidence; turn what bank data can't settle into document requests (EMI split, Form 16 gross salary, 80G share, landlord PAN) and flag possible undeclared income instead of adding or dropping it. Reconcile the profile against AIS / 26AS / W-2 / 1099 / P60 data supplied as CSV (`tax/reported.py`), classifying each item (match, under-declared, over-declared, not in statement, unclaimed/excess credit, info) and claiming reported TDS/advance tax as credits.
- **Context / Problem:** Bank statements are the data users have, but they mislead a naive reader: credits are net pay, EMIs mix principal and interest, an overseas "tuition" payment is a remittance. Tax departments match returns against third-party reports automatically, and mismatches cause most notices.
- **Alternatives Considered:** Asking an LLM to classify transactions (rejected: unverifiable and non-deterministic for a filing input); adding every income-like credit to the return (rejected: reimbursements and own transfers would be taxed); ignoring bank data and relying only on the profile (rejected: misses interest, premiums and tax paid that people forget).
- **Rationale:** A CA reads the bank statement to catch what the client forgot and to ask for the right documents. Doing that with explicit rules keeps every inclusion explainable and every omission visible.
- **Consequences:** Pattern rules miss unusual descriptions (they go untagged, not mis-tagged, and the user can state figures in the profile). The reported-statement CSV is a simple common format, not the portal's native JSON/PDF, so the user exports or types it.
- **Related Documentation:** `docs/14_tax_assistant.md` sections 6-7, `scripts/make_tax_samples.py`, `tests/test_tax_classify.py`

### DEC-036 - Return Forms, Deadlines, Prepayment Interest, Compliance Flags and Exact-Saving Planner

- **Date:** 2026-12-28
- **Area:** Tax
- **Status:** DECIDED
- **Decision:** Add `tax/forms.py` (India ITR-1/2/3/4 eligibility with ruled-out reasons, mandatory-filing tests, schedules; US 1040 schedules; UK Self Assessment need), `tax/advance.py` (India installments with s.234B/234C interest under Rule 119A rounding; US safe harbor; UK payments on account), `tax/compliance.py` (dated deadlines; severity-ranked flags with rule, transactions and action) and `tax/planner.py` (savings computed by rerunning the full computation under the cheapest position, each with a deadline after which it is reported as missed). Packs gain compliance thresholds (SFT, LRS TCS, 194-IB, must-file limits, US deferral and foreign-reporting limits, UK ISA allowance).
- **Context / Problem:** A computation alone is not a CA's job: clients need the right form, the dates, the interest they're accruing, the risks in their bank data, and what to do differently.
- **Alternatives Considered:** Percentage rules of thumb for savings ("30% of what you invest") (rejected: wrong around rebates, surcharge thresholds, tapers and regime switches); flagging every large transaction (rejected: noise; flags are tied to specific reporting rules); LLM-generated advice (rejected: unverifiable).
- **Rationale:** Exact recomputation keeps every suggested saving true by construction. Tying flags to named rules and transaction ids makes them reviewable and explains why each matters.
- **Consequences:** Form eligibility follows the AY 2026-27 rules in the pack and needs review when forms change. Penalties without fixed formulas (US Form 2210 amounts, s.270A) are described, not computed. Planner suggestions are limited to provisions the engines model.
- **Related Documentation:** `docs/14_tax_assistant.md` sections 8-11, `tests/test_tax_compliance.py`

### DEC-037 - Scope Extension: Tax Preparation Assistant (partially supersedes DEC-008 / SR-003)

- **Date:** 2026-12-28
- **Area:** Safety / Scope, Tax
- **Status:** DECIDED
- **Decision:** Tax computation, return preparation, compliance checks and tax planning within legal provisions are now in scope, delivered by a separate deterministic tax advisor (`tax/advisor.py`, `tax/report.py`, `tax/cli.py`) that follows the agent lifecycle and returns an `AgentState`. `cli.answer` routes tax questions to it (also tax-flavoured questions when a profile is loaded, unless plainly about spending); the spending agent (`runtime.agent.run`) keeps its boundary and still declines tax requests, so EVAL cases on that boundary remain valid. Every answer is grounded in a verified computation, states the rule pack and law, is `incomplete` rather than confident when salary data is missing, and carries a disclaimer that it is an estimate for professional review. Still out of scope: filing returns, paying tax, moving money, investment/credit/loan advice.
- **Context / Problem:** The user asked for the agent to solve a chartered accountant's problems so people can use it when filing income-tax returns in any country. DEC-008 and requirement SR-003 excluded tax advice and filing for the initial scope and said this could only change through a later scope decision; this is that decision.
- **Alternatives Considered:** Keep tax out of scope (rejected: the user's explicit direction); let the LLM loop answer tax questions (rejected: unverifiable); route every question mentioning money to tax (rejected: spending questions must stay with the spending agent); allow e-filing on the user's behalf (rejected: an irreversible external action with legal effect).
- **Rationale:** The project's verification machinery is what makes tax help responsible: exact, independently rechecked figures with sources and stated assumptions, plus a hard line at filing and payments.
- **Consequences:** DEC-008 is partially superseded (tax computation and preparation now allowed; filing still excluded). SR-003 is amended accordingly. AR-016 still holds for the spending agent: it does not silently extend into tax; the separate advisor answers only questions that are about tax.
- **Related Documentation:** `docs/14_tax_assistant.md` sections 12-16, `docs/02_requirements.md` (SR-003), `tests/test_tax_advisor.py`

### DEC-038 - MCP Server Instead of a LangChain Dependency

- **Date:** 2026-12-28
- **Area:** Integration / Distribution
- **Status:** DECIDED
- **Decision:** Expose the verified tools through a Model Context Protocol server (`mcp_server.py`, `personal-finance-agent mcp`). It is written with the standard library only: JSON-RPC 2.0 over stdio, protocol versions 2025-06-18 / 2025-03-26 / 2024-11-05. It offers seven read-only tools (`load_data`, `dataset_summary`, `month_overview`, `ask`, `tax_packs`, `tax_starter_profile`, `tax_report`) built on the already-tested overview, agent and tax-report code. File reads are limited to the working directory and `--root` folders, with paths and symlinks resolved first. `ask` always uses the deterministic agent. The `initialize` instructions tell the client's model to quote figures as returned, to present tax results as estimates for professional review, and that results reach its model.
- **Context / Problem:** The user asked whether LangChain is used. It isn't (DEC-019, DEC-023), but LangChain / LangGraph users, Claude Desktop, Claude Code and Cursor should be able to use the agent.
- **Alternatives Considered:** A LangChain dependency or tool wrappers in the core (rejected: breaks the zero-dependency core and DEC-019, and serves one framework only); an optional `[langchain]` extra (deferred: `langchain-mcp-adapters` already turns MCP tools into LangChain tools); the official `mcp` Python SDK as a runtime dependency (rejected for the same reason; it is used as the *client* in `scripts/mcp_sdk_check.py` to prove compatibility); exposing the five raw analytical tools (rejected: they take `Period` objects and transaction sequences, while the overview and agent already return verified, serialisable results); HTTP transport (deferred: stdio is what desktop clients launch, and it avoids a network listener).
- **Rationale:** One small server reaches every MCP client and framework while computation and verification stay in this project's code. The model only chooses tools and phrases answers.
- **Consequences:** Tool results are sent to the client's model, which may be a cloud model; this is documented, and stated in the server instructions. The server is a second distribution channel alongside the skill. Future work: MCP resources (the workpaper), prompts, and HTTP transport.
- **Related Documentation:** `docs/15_mcp_server.md`, `tests/test_mcp_server.py`, `scripts/mcp_sdk_check.py`

### DEC-039 - Answer the Whole Question or Say What Is Left Out

- **Date:** 2026-12-28
- **Area:** Agent Runtime / Evaluation
- **Status:** DECIDED
- **Decision:** (1) Every month the user names is planned, including the months inside "June to September", and a combined total is given only over verified months. (2) "Why" questions get a breakdown: changes per category and merchant between two months, or the largest categories of one month. The breakdowns are bounded follow-ups in `replanning.py`. (3) A merchant, category or number of entries named in the request is used in the reply; partial lists say "Top 3 of 24"; a filter that could not be applied is admitted. (4) No comparison is made with a month that has no recorded spending; the reply asks for that month's data. (5) A count below 1, a month that does not exist, or a comparison of more than two months gets a question back.
- **Context / Problem:** The 19 replies that need review were read by hand on 2026-12-28 (12 verdicts by Mithra, 7 by Claude): 11 pass, 7 fail, 1 unsure. The 7 failures were EVAL-006, 007, 017, 018, 019, 025 and 028. Automatic scoring had shown 0 failures, because each figure was correct even where the answer was incomplete.
- **Alternatives Considered:** Special handling per evaluation case (rejected: hides the general fault); adding the breakdowns to the shared plan (rejected: the model-driven loop runs that plan within four tool calls, DEC-023); new analytical tools for multi-month totals and category changes (deferred: the figures follow from results already verified).
- **Rationale:** A correct figure that answers a different question is still a wrong answer.
- **Consequences:** `runtime/evidence.py` derives a few figures from verified results: sums over distinct months, and changes that must add up to the verified total change. The grounding gate accepts them. Verification is now matched to each result rather than to the tool name, so one verified month cannot vouch for another. The evaluation runner accepts a clarifying question when a case supplies an invalid argument on purpose; before, EVAL-025 could pass only by ignoring the invalid number. Automatic results are unchanged (9 pass, 0 fail, 19 need review) because those 19 cases always go to a reviewer. Known limits: comparisons and largest-expense lists cannot be filtered by merchant or category (the reply says so); names are found only after "at" or "on"; in the model-driven loop the model writes the reply, so completeness is not enforced there.
- **Related Documentation:** `tests/test_answer_completeness.py`, `src/personal_finance_agent/runtime/evidence.py`

### DEC-040 - Blind Evaluation, and Asking Instead of Guessing

- **Date:** 2026-12-28
- **Area:** Evaluation / Agent Runtime
- **Status:** DECIDED
- **Decision:** Measure the deterministic agent on generated data and wording it was not built around (`eval/blind.py`), and report wrong answers separately from declined ones. In the agent: merchants from the user's own data are recognised in any wording; a named shop or category can be compared between two months; and when a question about a total holds a word the agent cannot place, it asks instead of giving the overall total.
- **Context / Problem:** After DEC-039 the 28 catalogued cases could no longer show whether the agent generalises. The first blind run found 6.1% wrong answers, and adding wordings alone raised that to 8.1% on the next unseen set: understanding more phrasings also meant guessing more.
- **Alternatives Considered:** More catalogue cases (kept as a regression check, but they invite tuning); an LLM as judge (rejected: expected answers can be computed exactly); more patterns without a safety net (rejected on the evidence above).
- **Rationale:** For money, "I'm not sure what you mean" costs far less than a confident wrong figure.
- **Consequences:** On the final unseen set: 82.6% correct, 15.6% no answer, 1.8% wrong (`main` before: 18.5% / 53.0% / 28.4%). Limits are listed in `docs/07_testing_and_evaluation.md` section 34.13. Replaces the DEC-039 limits on names after "at" or "on" and on comparisons by shop or category; largest-expense lists still cannot be filtered.
- **Related Documentation:** `eval/blind.py`, `tests/test_blind_evaluation.py`

### DEC-041 - Money Check-up

- **Date:** 2026-12-28
- **Area:** Analytics
- **Status:** DECIDED
- **Decision:** Add a rule-based review of the whole dataset (`checkup.py`): monthly cash flow and savings rate, regular payments with their yearly cost, price changes, and possible double charges. Available as `personal-finance-agent checkup`, through `ask` (which the web UI uses) and as the MCP tool `money_checkup`.
- **Context / Problem:** The agent explained past spending but did not look for what an adviser checks first: what is left each month, what is committed, and what looks wrong.
- **Alternatives Considered:** Statistical anomaly detection (rejected: hard to explain or verify on a few months of data); cancellation or budgeting advice (rejected: DEC-008); treating any monthly payee as a subscription (rejected: groceries and books would qualify).
- **Rationale:** Each rule fits in one sentence and each finding lists its transactions, so it can be re-tested. Rules prefer missing a case to raising a false one.
- **Consequences:** `verify_checkup` recomputes totals separately and re-tests each finding; it does not prove that no finding was missed. Two payments alone are called "possible". Bills whose amount varies every month are not listed. A month with income but no recorded spending gets no savings rate. Tested on synthetic data only.
- **Related Documentation:** `tests/test_checkup.py`

### DEC-042 - Ask About Large Payments Instead of Guessing

- **Date:** 2026-12-29
- **Area:** Data Ingestion / Analytics
- **Status:** DECIDED
- **Decision:** When one payment is at least 25% of the spending in a file (with 10 or more payments), ask the user whether it is spending or a move between their own accounts. Remember the answer per payee (`own_accounts.py`, `payees` command) and apply it before any calculation. Until answered, it counts as spending and the answer says so.
- **Context / Problem:** On a real statement, one transfer to the user's own account was more than half of the reported spending. Nothing in the file shows that.
- **Alternatives Considered:** Guess from the name or amount (rejected: relatives share names, and a wrong guess hides real spending); let the model decide (rejected: cannot be verified); match both sides across two statements (possible later; needs several files loaded together).
- **Rationale:** Only the user knows. One question is cheaper than a wrong total.
- **Consequences:** Names must match exactly apart from case, spacing and punctuation. An answer applies to every payment to or from that payee, both ways. Smaller transfers are not asked about, but can be marked the same way. Several large payments to one payee are one question. The web page asks too, and its answer can be undone there.
- **Related Documentation:** `tests/test_own_accounts.py`

## 5. Decisions by Engineering Area

| Area | Current Status |
|---|---|
| Problem Definition | Decided |
| Scope | Decided |
| Requirements | Decided at initial level |
| System Architecture | Initial design decided |
| Agent Architecture | Initial single-agent design decided |
| Data Model | Initial logical model decided |
| Data Ingestion | Canonical CSV, plus PDF/text statements accepted only when they reconcile against printed balances (DEC-032) |
| Analytical Tools | First five deterministic capabilities implemented within the established boundaries |
| Agent Runtime | Deterministic runtime scaffold implemented (lifecycle, state, understanding, planning, tools, replanning, response) |
| LLM Abstraction | Provider-neutral interface and FakeLLMClient implemented; shared `create_llm_client` factory (DEC-026) |
| LLM Provider Adapter | `OllamaLLMClient` (stdlib HTTP) and experimental `GeminiLLMClient` (optional `gemini` extra, DEC-026) behind `LLMClient` |
| LLM-Driven Execution Loop | Decision recorded (DEC-023, provisional/experimental); implementation complete 2026-09-11, awaiting review: `tests/test_llm_loop.py` 35/35 passing, full suite 210/210, live `qwen3:1.7b` verified (see Experiment 6 in `docs/11_local_llm_integration.md`) |
| Local Inference | Feasibility experiments complete (Ollama 0.33.3, Qwen3 4B + 1.7B on M2/8 GB); Qwen3 1.7B provisionally selected for MVP |
| LLM / Model Selection | PROVISIONAL — Qwen3 1.7B (not permanent) |
| Memory | OPEN/TBD; persistent memory not required initially |
| RAG | OPEN/TBD; not required initially unless justified |
| Database | OPEN/TBD; not required initially |
| External APIs | OPEN/TBD |
| User Interface | CLI (DEC-027) and local web UI (DEC-033: React app + stdlib JSON API via `serve`) |
| Configuration | Implemented (DEC-031): `config.py`, defaults < `PFA_*` environment < CLI flags; secrets stay with provider adapters |
| Testing Strategy | Initial strategy decided |
| Evaluation Strategy | Initial strategy decided |
| Observability | Implemented (DEC-031): execution ids, structured lifecycle events, run summaries, opt-in text/JSON-lines logging with request redaction |
| Deployment | Initial local-first approach decided |
| Containerization | Future consideration; not required initially |
| Security / Privacy | Initial principles decided; implementation TBD |
| Multi-Agent Architecture | Future consideration; not part of the MVP |
| Tax | Rule-pack tax engine for IN/US/UK plus a generic engine for any country, with independent verification (DEC-034) |
| Integration | MCP server over stdio for Claude Desktop, Claude Code, Cursor and LangChain/LangGraph; no framework dependency (DEC-038) |

TBD items are not decisions. They remain open until a later requirement, implementation result, or evaluation establishes a justified choice.

## 6. Superseded Decisions

| Decision | Superseded by | What changed |
|---|---|---|
| DEC-008 Scope Boundary (in part) | DEC-037 | Tax computation, return preparation, compliance checks and planning are in scope through the tax advisor; filing, payments, money movement, investment/credit/loan advice remain excluded |

## 7. Change Log

| Date | Change | Reason | Related Decision |
|---|---|---|---|
| TBD | Project documentation and architecture established as the initial baseline. | Establish the starting engineering record. | DEC-001 through DEC-010 |
| 2026-08-09 | Deterministic foundation slice implemented: canonical transaction model, CSV loading and validation, normalization, five analytical capabilities, deterministic verification, synthetic dataset, and 84 unit tests. | Provide verified deterministic capabilities before any agent development. | DEC-011 through DEC-014 |
| 2026-08-09 | Deterministic agent runtime implemented: explicit lifecycle state (`runtime/state.py`), deterministic understanding (`runtime/understanding.py`), planning (`runtime/planning.py`), tool/action interface (`runtime/tools.py`), verification wiring (`runtime/checks.py`), bounded replanning (`runtime/replanning.py`), grounded response generation (`runtime/response.py`), and the runtime loop (`runtime/agent.py`). | Establish the agent lifecycle, interfaces, and state representation before any LLM is introduced. | DEC-015 through DEC-018 |
| 2026-08-09 | Provider-neutral LLM abstraction implemented: `llm/client.py` (`LLMClient` interface and response validation), `llm/types.py` (structured response types), `llm/tool_definitions.py` (model-facing tool metadata), `llm/errors.py` (typed failure vocabulary), `llm/fake.py` (deterministic `FakeLLMClient`), and an injectable `llm_client` boundary on `run()` and `Agent`. | Establish the LLM boundary before any provider selection, keeping the deterministic runtime authoritative and unchanged. | DEC-019 |
| 2026-08-09 | Local LLM experiment designed: Ollama + Qwen3 4B proposed as the first experimental backend; documented in `docs/11_local_llm_integration.md`. No runtime, SDK, model download, or inference code introduced. | Evaluate local inference before committing to a paid hosted API; preserve the provider-neutral `LLMClient` boundary. | DEC-020 |
| 2026-08-09 | Local LLM feasibility experiments completed on Apple M2 (8 GB) with Ollama 0.33.3, comparing Qwen3 4B and Qwen3 1.7B. Qwen3 1.7B provisionally selected as the first MVP model (DEC-021); Qwen3 4B retained as evaluation baseline. | Empirical results favored 1.7B for latency on constrained hardware while 4B showed stronger reasoning; provider-neutral `LLMClient` boundary preserved. | DEC-021 |
| 2026-08-09 | First concrete provider adapter implemented: `OllamaLLMClient` (`llm/ollama.py`) adapts the provider-neutral `LLMClient` to Ollama's local HTTP API using stdlib only (no SDK); non-streaming, configurable model/URL/timeout, request-dependent JSON format, provider errors mapped to the existing error hierarchy (DEC-022). | Make the provider-neutral abstraction executable against a real model while keeping the project dependency-light. | DEC-022 |
| 2026-08-09 | LLM-driven agent execution loop designed and approved (DEC-023): `runtime/llm_loop.py` wires `LLMClient.complete()` → `validate_model_response` + `validate_llm_tool_call` → existing `tools.execute_tool` → existing `checks.verify_for` → `AgentState.update`; bounded loop (6 steps / 4 tool calls / 2 repeats / 1 retry) with a deterministic grounding gate on final responses. Uses `FakeLLMClient` for unit tests; live Qwen3 test lives under `tests/integration/`. | Connect the provider-neutral LLM abstraction to the deterministic runtime as a reasoning subroutine while keeping the runtime the control boundary. | DEC-023 |
| 2026-09-11 | LLM-driven loop implementation completed and verified (DEC-023, provisional/experimental, awaiting review): `tests/test_llm_loop.py` 35/35 passing (FakeLLMClient), full suite 210/210 passing; live Ollama `qwen3:1.7b` re-verified on spending-change prompt (two grounded `response_complete` runs; earlier session run additionally exercised the budget-bound fallback path; see Experiment 6 in `docs/11_local_llm_integration.md`). Reversed periods rejected (not normalized); hybrid gap-fill kept with consume-by-name dedup + budget checks; currency-anchored grounding gate. | Record implementation evidence without changing DEC-023 status. | DEC-023 |
| 2026-09-11 | Finalized evaluation specification (DEC-024, provisional): machine-readable case set under `eval/` (ground_truth.json, datasets.json, cases_core.json, cases_robust.json, cases.json) with a primary core benchmark (EVAL-001..020), a separate robustness/edge suite (EVAL-021..028), a 10-dimension scoring rubric, valid-trajectory definition, automated vs. human evaluation boundaries, and expected report structure. Ground truth generated from deterministic analytics. No runner built; no live evaluation performed. DEC-023 stays PROPOSED. | Define unambiguously what an evaluation runner will execute before building it. | DEC-024 |
| 2026-09-12 | Evaluation CLI wired for LLM mode: `eval/__main__.py` now accepts `--mode llm`, `--model`, `--base-url`, `--timeout`; constructs `OllamaLLMClient` with Qwen3 1.7B default; injects client and `LLMLoopConfig` into `EvaluationRunner`; preserves deterministic mode unchanged. Tests verify deterministic path, LLM client injection, model identifier in report metadata, and no live Ollama calls in unit tests (using `FakeLLMClient`). | Enable first real LLM evaluation run against existing OllamaLLMClient without modifying production code. | DEC-024 |
| 2026-09-12 | Understanding layer fixes applied to `runtime/understanding.py`: (1) Reordered `_INTENT_PATTERNS` to preserve relative priority (SPENDING_CHANGE_EXPLANATION moved to end to avoid hijacking merchant queries); (2) Added `CATEGORY_SYNONYMS = {"food": "dining"}` with auto-mapping in `understand()`; (3) Narrowed "how much" patterns to avoid false positives on "spending increase"/"spend income"; (4) Added `UNSUPPORTED_KEYWORDS = ("tax", "investment", "credit", "loan")` pre-check. | Fix 5 of 8 reproducible LLM evaluation FAIL cases (EVAL-006, 011, 013, 016, 017, 018). | DEC-024 |
| 2026-09-12 | Intent preservation fix in `runtime/understanding.py`: when `understand()` recognizes an intent but finds no period, it now preserves the classified intent (e.g., CATEGORY_ANALYSIS) instead of overwriting it to AMBIGUOUS. Only `intent_status` is set to AMBIGUOUS. | Fix EVAL-011 actual_intent mismatch (was "ambiguous", expected "category_analysis"). | DEC-024 |
| 2026-09-12 | Deterministic intent enforced as constraint in LLM system prompt: `build_llm_request` in `runtime/llm_loop.py` changed from "Use this as guidance, not as a constraint to override" to "You must follow this intent and must not override it." | Fix EVAL-004 (LLM overrode MERCHANT_ANALYSIS → NOTEWORTHY_TRANSACTIONS). | DEC-024 |
| 2026-09-12 | Evaluation case definitions updated: EVAL-009 expected_intent changed from "ambiguous" to "spending_summary"; EVAL-010 from "ambiguous" to "spending_change_explanation"; EVAL-011 fact_establishing_tools and expected_deterministic_facts cleared (agent returns AMBIGUOUS without calling tools). Cases now reflect corrected intent recognition behavior. | Align case definitions with deterministic understanding behavior after synonym and intent-preservation fixes. | DEC-024 |
| 2026-12-26 | Fixed reversed period order in comparisons (EVAL-008 reported a decrease as an increase), year handling for bare months, and word-boundary month matching; single-period questions about a change now ask for clarification; comparisons flag months with no recorded spending; evaluation scorer corrections. Deterministic eval: 9 pass / 0 fail / 19 review. | Wrong user-visible answer and scorer/case inconsistencies. | DEC-028 |
| 2026-12-26 | `google-genai` moved to the optional `gemini` extra; Gemini unit tests updated for millisecond timeouts; live provider tests gated behind `PFA_LIVE_TESTS=1`; previously committed `eval/results/` files untracked (the directory was already ignored). | Keep the core stdlib-only and the default test run offline and deterministic. | DEC-026 |
| 2026-12-26 | User-facing CLI added (`personal-finance-agent ask/chat/check`, `--json`, `--trace`, `--provider`); `main.py` delegates to it; eval CLI uses the shared provider factory. | First way to run the agent on a user's own data. | DEC-027 |
| 2026-12-26 | Licensed under PolyForm Noncommercial 1.0.0; agent packaged as a bundled SKILL.md skill (`scripts/build_skill.py`, `skill/`), with a draft marketplace listing and standalone bundle tests. | Enable monetized distribution while keeping the code public for noncommercial use. | DEC-029, DEC-030 |
| 2026-12-26 | Milestone 7 completed: execution ids and timing, structured lifecycle events, `execution_completed` summaries, categorized errors in both agent paths, unexpected-exception containment, opt-in logging (`-v`, `--log-file`, JSON lines) with request redaction, and central `config.py` with `PFA_*` environment variables. | Make every execution inspectable and keep failures from silently becoming answers or crashes. | DEC-031 |
| 2026-12-26 | Statement import: PDF/text bank and card statements parsed, directions resolved (markers, columns, convention, running-balance solving), and reconciled to the cent against every printed balance and total; failures located by page and line; `import` command and statement support in `ask`/`chat`/`check`; `pypdf` optional extra bundled into the skill; synthetic statement generator and committed sample PDFs. | Let users analyze the statements they actually have without trusting unverified extraction. | DEC-032 |
| 2026-12-26 | Local web UI: `personal-finance-agent serve` with a stdlib JSON API (dataset, upload, verified month overview, ask) and a React + TypeScript app (data rail with statement receipt, overview with verified charts, ask panel with proof trail and "Show the work"); local-only protections; committed build; API tests and a DevTools-driven screenshot script. | Let the agent be used and tested as a person would, with its verification visible. | DEC-033 |
| 2026-12-28 | Tax engine: versioned JSON rule packs (IN 2025-26/2026-27, US 2025/2026, UK 2025-26/2026-27, AU 2025-26/2026-27, generic template), taxpayer profile with field-level evidence, India/US/UK/generic engines, regime comparison with old-regime break-even, and independent verification; 39 hand-computed tests. | Let the agent do a chartered accountant's computation for any country, with every figure traceable and rechecked. | DEC-034 |
| 2026-12-28 | Tax reading of bank data (rules-based tagging, profile derivation with evidence, document requests, undeclared-income flags) and AIS/26AS/W-2/1099/P60 reconciliation with automatic TDS credits; synthetic Indian taxpayer sample (FY 2025-26 bank CSV, profile, AIS) plus US/UK profiles. | Catch what a client forgets and what the tax department will match, before filing. | DEC-035 |
| 2026-12-28 | Tax compliance: ITR/1040/SA form selection with ruled-out reasons and mandatory-filing tests, dated deadlines, advance-tax plans with s.234B/234C interest (US safe harbor, UK payments on account), severity-ranked compliance flags, and a planner whose savings are exact recomputations with deadlines. | Cover the rest of a CA's pre-filing work: form, dates, interest, risks, and legal savings. | DEC-036 |
| 2026-12-28 | Tax advisor and CLI: full CA review (`build_tax_report`) with a markdown workpaper, tax intents answered through the agent lifecycle (`answer_tax`, execution mode `tax`), routing in `ask`/`chat`, `personal-finance-agent tax` with sections, `packs` and `init`; scope extended by DEC-037; skill instructions updated; `scripts/demo_tax.sh`. Deterministic eval unchanged (9 pass / 0 fail / 19 review). | Let people use the agent while filing returns, with the same verification guarantees as spending answers. | DEC-037 |
| 2026-12-28 | Web Tax tab: `/api/tax/packs`, `/starter`, `/inputs`, `/sample`, `/report` (`web/tax_api.py`, inputs in memory only, Origin-checked, 1 MB cap); React Tax view with quick fields and JSON profile, statement CSV, as-of date, the full review and workpaper/JSON downloads; Ask uses the tax inputs; `serve --profile/--reported/--today` pre-fills; `parse_reported` for CSV text; screenshot script covers the tab. | Make the tax assistant usable without the command line. | DEC-033, DEC-037 |
| 2026-12-28 | MCP server: `personal-finance-agent mcp` (stdlib JSON-RPC over stdio), seven read-only tools over the verified overview, agent and tax report, file access limited to allowed roots, 19 tests, `scripts/mcp_sdk_check.py` against the official SDK client, `docs/15_mcp_server.md`. | Let MCP clients and LangChain/LangGraph agents use the verified tools without adding a framework. | DEC-038 |
| 2026-12-28 | Complete answers: multi-month totals and ranges, explained changes, named merchants and categories, requested counts, no comparison with a month that has no data, clarifying questions for invalid numbers and months; runner accepts rejection of deliberately invalid arguments; 28 tests in `tests/test_answer_completeness.py`. | Seven of the 19 hand-reviewed evaluation replies failed. | DEC-039 |
| 2026-12-28 | Blind evaluation (four wording sets, random data, independent answers) and the agent faults it found: known merchants in any wording, comparisons by shop or category, questions back for words it cannot place. | Check that the DEC-039 fixes hold beyond the 28 known questions. | DEC-040 |
| 2026-12-28 | Money check-up: cash flow and savings rate, regular payments, price changes, possible double charges, with independent verification; CLI, `ask` and MCP. | Cover what an adviser looks at first. | DEC-041 |
| 2026-12-29 | Skill package 0.2.0: instructions cover every command (check-up, web page, MCP), the synthetic tax example is bundled, privacy text says that the agent using the skill reads its answers, and the listing draft matches the current features. Tests check that every command is explained and every example file exists. | The packaged skill lagged behind the agent. | DEC-041, DEC-038 |
| 2026-12-29 | Skill 0.2.1: one plain command, and a rule to stop and ask when the tool cannot run instead of working figures out by hand. | In a Claude Code trial the agent summed a file itself when the tool was blocked, and missed a bill. | DEC-041 |
| 2026-12-29 | Statement reader (skill 0.2.2): lakh-style commas, "Narration" and "Remarks" headings, summary balances printed above or below the transactions, labels stacked over values, value-date columns, column positions per page, centred narrations, and payee names from UPI/NEFT/IMPS/ACH/POS narrations. Balance checks are unchanged; tests remove and alter every row of two browser-printed statements and all are refused. | Two made-up statements laid out like Indian and US bank statements were refused although they were correct. Real bank statements are still untested. | DEC-032 |
| 2026-12-29 | Statement reader (skill 0.2.3): detect PDFs whose invisible text disagrees with the printed page, and read the printed page with macOS text recognition instead; card summary boxes; serial number and reward point columns. | A real card statement hid different amounts behind the printed ones, so its text would have given wrong figures. | DEC-032 |
| 2026-12-29 | Card instalments (skill 0.2.4): a purchase cancelled by an equal credit and billed as instalments is left out of spending, with a note; card-number headings no longer join payee names. | On a real statement the full purchase and its first instalment were both counted as spending. | DEC-032 |
| 2026-12-29 | Savings statements (skill 0.2.5): "0" in an empty column, currency from the account table, opening balance lines with text printed over them, star-separated NEFT narrations, and card-safety warnings no longer mistaken for a card statement. | A second real statement was refused. | DEC-032 |
| 2026-12-29 | Own-account transfers (skill 0.2.6): question about unusually large payments, saved answers, `payees` command. | A transfer between the user's own accounts was counted as spending. | DEC-042 |
| 2026-12-29 | Web page questions and whole years (skill 0.2.7): the page asks whether large payments went to the user's own account (`POST /api/payees`, with undo); one question per payee; "in 2026" means that year's months in the data. | Web testing: the page counted an own-account transfer without asking, asked twice about one payee, and did not understand a year. | DEC-042 |
| 2026-12-29 | Experimental LLM loop: the model sees every category (up to 25) and whether a named merchant has purchases; answers wrapped in JSON are unwrapped, then checked as before. Keys can be kept in a git-ignored `.env`. | On made-up data, `gemini-3.5-flash-lite` showed raw JSON, was vague about an absent merchant and listed 5 of 10 categories. After the change, one rerun of those three questions was correct. | DEC-023 |
| 2026-12-29 | Default Gemini model is now `gemini-3.5-flash-lite` (was `gemini-3.7-flash`). | One question on made-up data took about 7 s against 74 s (one run each). 28-case evaluation with the new default, one run: 9 pass and 0 fail automatically, 19 need human judgement; 15 of the 28 reach the model. | DEC-023 |
| 2026-12-29 | LLM loop: when a month the user asks about has no recorded spending, the runtime words the answer (`missing_data`), not the model; the model is told to say what an amount is made of when asked why. | The model reported a month without data as zero spending. 28 cases rerun with `gemini-3.5-flash-lite` on made-up data, one run: 9 pass, 1 fail (Google returned 503, high demand; the same question was answered correctly in a separate run), 18 need human judgement. | DEC-023 |
| 2026-12-29 | When the chosen model fails (busy, over quota, timeout, invalid output), the command line and web page answer with the local calculator and say so (`model_fallback`); the cause stays in the details. | Google returned 503 during an evaluation and the user would have seen a raw error. The evaluation calls the loop directly, so a fallback is never counted as a model answer. | DEC-023 |
| 2026-12-29 | Money left out of spending is explained in code (`left_out.py`): a question about one payment that is a transfer, income or refund is answered from the records without a model, and a large transfer adds a "Not counted" line. Models no longer get bank descriptions or transaction ids, and long numbers and payment IDs inside payee names are hidden. | A model said a transfer the user remembered did not exist, and a bank reference number was sent to it although the notice did not say so. | DEC-023, DEC-042 |
| 2026-12-29 | Web page redesign: the month as one panel with a bar per day and the money moved between own accounts; answers show lists as bars, one quiet "Amounts checked" line instead of badges and steps, progress one step at a time, a notice of what a model gets before it is switched on, and a chat that can be widened by dragging. | User feedback: the step list and highlights were distracting and the "Verified answer" badge claimed more than the check covers. | - |
| 2026-12-29 | Payments above or below an amount (skill 0.2.8, `by_amount.py`): "any payment bigger than 5000 in November?" is answered in code from the verified list of expenses, and names a transfer that was left out. Questions about a total, or about one shop or category, are handled as before. | The question was declined with and without a model. | DEC-023 |
| 2026-12-29 | Choosing a day in the calendar opens its payments in a popup on that date and marks them in the lists (0.2.9). Moves to an own account are listed as not counted. The month overview now returns each day's payments. | User request: see what was paid on one day. | - |
| 2026-12-29 | Month view redrawn in the page's original blue-on-white theme: a calendar with days of equal size, shaded in four steps by the order of their spending (discs sized by amount were tried first, but one large payment dwarfed every other day), month buttons that carry their totals (replacing the monthly chart), and no box when a file has no categories. | User feedback: the dark blue panel looked out of place and the page was not refined. | - |
| 2026-12-29 | Card bills on bank statements (0.2.10): a payment row that names a credit card no longer makes the file a card statement, and if the wording still suggests a card but only the bank reading reconciles, the balances decide. Paying a card's bill is a transfer in more wordings; "debit card payment" and "card payment to SHOP" are now spending. | A comparison on made-up files showed a good bank PDF being refused and its card bill counted as spending. | - |
| 2026-12-29 | Statements that print balances as "CR." or "DR." are read, and a statement that names no currency is taken as rupees when the account's own IFSC is printed above its rows (0.2.11). "Rs" alone is still not enough. | A real savings statement was refused with "no transaction rows found". | - |
| 2026-12-29 | Questions about money that came in (0.2.12, `money_in.py`): how much, who paid, the biggest deposit, one payer, or money marked as salary or interest. Answered in code from the income records, never by a model; refunds and own-account transfers are left out, and an unclear time is asked about. A month with income and no spending shows the money that came in and who paid, instead of a zero and empty boxes. | A real savings statement had only deposits: the page showed zero and the question was declined. | DEC-023 |
| 2026-12-29 | The page points things out and follows the conversation (0.2.13). `notices.py`: at most five observations from fixed rules (double charges, price rises, unusual payments, overspending, changes, bank fees, regular payments), or a line saying nothing stood out. `follow_up.py`: "and October?", "why?" or "on what?" is rewritten as a full question from the one before it, answered as usual, and shown as "Taken as: ..."; an unclear follow-up is not guessed. Both work without a model. | User feedback: it did not feel like an advanced assistant. | DEC-023 |
| 2026-12-29 | Payments are sorted into groups when a file has none (0.2.14, `sorting.py`): well-known shops, plain words such as "pharmacy", and bank wording for fees and cash. Unknown names, and people's names, stay "Not sorted yet"; the user's choice always wins and is kept in `categories.json` on their computer (online, only while the page is open). A file with its own categories is left alone. | Bank statements carry no categories, so "Where it went" was missing for most real files. | DEC-042 |
| 2026-12-29 | Several files at once in the web page (0.2.15, `together.py`): payments printed in two files of one account count once, a card bill is matched to the card's own statement, and equal amounts leaving one account and reaching another are asked about, never assumed. Each file can be removed, and what was done is written under the list. The command line and skill still take one file. | One month or one account is rarely the whole picture, and a move between two accounts looked like both spending and income. | DEC-042 |
| 2026-12-29 | What to expect next (0.2.16, `outlook.py`): monthly payments and income that should come again, and a month-end estimate when the last month is under way (spent so far, plus regular payments still expected, plus everyday spending at the same daily pace). It counts from the last day in the data, never from today, and is always called an estimate. No estimate is given with fewer than 10 days or 5 everyday payments, or for any later month. | The tool only looked back. | DEC-042 |
| 2026-12-29 | Everyday wordings in the web page (0.2.17, `rephrase.py`): a question that got no answer is matched to a known one, such as "where did my money go in September", only when every word in it is understood; the reading is shown as "Taken as". Misspelled months, shops and groups are corrected when exactly one name is close. | Plain wordings were declined; a model would need a key, a large download or sending data out. | DEC-037 |
| 2026-12-29 | Averages and dates (0.2.18, `pace.py`): average spend per day, week, month or payment, the day or month with the most spending, and when a shop or bill was last paid. The answer states what it divided by, monthly averages use whole months only, and an unknown word gets a question back. | These questions were answered with the month's total, which is a different thing. | DEC-042 |
| 2026-12-29 | Plan page and the month in short (0.2.19, `coach.py`): monthly limits and a saving goal, with what is left per day in a month under way; sliders for "what if you spent less", from usual amounts and without costs that are hard to change; and the latest month told in a few sentences with one thing to do. Goals are kept only in the browser. | The page answered questions but did not help anyone act on them. | DEC-042 |
| 2026-12-29 | AI coach and skill parity (0.2.20, `coach_chat.py`, `coach_cli.py`): in the local version with a model switched on, the model leads a conversation by looking figures up; amounts and percentages that no lookup returned are held back, bank descriptions are never sent, and a goal is only offered as a button. The command line, the skill and the MCP server gained what only the page could do: several files, everyday wordings, follow-ups, the month in short, goals, savings plans and what-ifs. The read-aloud button was removed. | The skill lagged behind the page, and the voice sounded bad. Tried with gemini-3.5-flash-lite on sample data, 2026-12-29: 7 of 12 questions answered before the free limit was reached. Not checked: whether a right amount is attached to the right name. | DEC-042 |
| 2026-12-29 | Both sides of a change (0.2.21): a month's lookup lists the groups that rose and fell since the month before, checked to add up to the whole difference, and the coach and skill are told to give both. | Asked why August cost more, the coach named the travel that fell away but not the shopping that cancelled most of it. Tried with gemini-3.5-flash-lite on sample data, 2026-12-29: 3 of 3 answers gave both sides, one run each. | DEC-042 |

## 8. Future Decision Areas

The following areas will require decisions as implementation and evaluation progress:

- Concrete transaction schema (resolved for the current slice by DEC-012; the final user-facing input contract remains open).
- Transaction categorization approach.
- Analytical functions and supported operation set.
- Anomaly or unusual-activity detection approach.
- LLM/model selection.
- Prompt and instruction design.
- Tool-calling mechanism.
- State implementation.
- Conversation handling and persistence.
- Evaluation dataset.
- Evaluation metrics and thresholds.
- Security implementation.
- Deployment target.
- Persistence and retention.
- External integrations.
- Possible multi-agent evolution.

These are decision areas, not predetermined solutions.

## 9. Decision-Making Principles

1. Solve the actual problem before adding complexity.
2. Prefer deterministic computation for deterministic tasks.
3. Use agentic reasoning where it provides genuine value.
4. Keep important outputs verifiable.
5. Prefer evidence over unsupported assumptions.
6. Make architecture understandable before making it sophisticated.
7. Introduce infrastructure only when justified by requirements.
8. Evaluate before optimizing.
9. Record why important decisions were made.
10. Preserve future extensibility without prematurely implementing future complexity.

## 10. How This Document Will Evolve

This is a living document. When a significant project decision changes:

1. Add a new decision record with a stable ID.
2. Explain the context and alternatives.
3. Record the rationale and consequences.
4. Link the relevant design or implementation documentation.
5. Mark the previous decision as **SUPERSEDED** when applicable.
6. Update the change log.

Project history should not be rewritten silently. A changed decision should preserve what changed and why.

## 11. Open Decision Questions

- Which exact transaction schema and input format will the MVP support?
- Which categorization approach will be implemented?
- Which analytical functions belong in the first working vertical slice?
- How will unusual and recurring spending be defined?
- Which model/provider, if any, will support request understanding and response generation?
- How will prompts and tool interaction be organized?
- What state and conversation handling will be implemented?
- What evaluation dataset, metrics, thresholds, and human rubric will be used?
- What observability implementation is appropriate beyond simple local logging?
- Is persistent storage required after the MVP workflow is evaluated?
- What interface and deployment target should be selected later?
- What security, privacy, retention, and external-integration controls will be required?
- Would a multi-agent design ever be justified by future requirements and evaluation?

These questions remain open and should not be resolved prematurely.

## 12. Current Baseline

The current documentation represents the initial project baseline: a simple, single-agent, transaction-analysis system with deterministic analytical capabilities, explicit verification, grounded responses, local-first implementation and operations, and evaluation-driven development. Implementation and evidence may change individual decisions as the project progresses; such changes should be recorded here rather than made silently.
