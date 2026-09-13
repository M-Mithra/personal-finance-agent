"""Command line entry point for the evaluation runner."""
from __future__ import annotations

import argparse
from pathlib import Path

from .models import ExecutionMode
from .runner import EvaluationRunner, serialize_report, LLMLoopConfig
from personal_finance_agent.llm import OllamaLLMClient, GeminiLLMClient


def _create_llm_client(args: argparse.Namespace) -> OllamaLLMClient | GeminiLLMClient:
    if args.provider == "ollama":
        return OllamaLLMClient(
            model=args.model,
            base_url=args.base_url,
            timeout=args.timeout,
        )
    if args.provider == "gemini":
        return GeminiLLMClient(
            model=args.model,
            timeout=args.timeout,
        )
    raise ValueError(f"Unknown provider: {args.provider}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Personal Finance Agent evaluation")
    parser.add_argument("--eval-dir", default="eval")
    parser.add_argument("--suite", choices=("core", "robustness"))
    parser.add_argument("--mode", choices=("deterministic", "llm"), default="deterministic")
    parser.add_argument("--output-dir", default="eval/results")
    parser.add_argument("--provider", choices=("ollama", "gemini"), default="ollama",
                        help="LLM provider to use (default: ollama)")
    parser.add_argument("--model", default="qwen3:1.7b", help="Model identifier (default: qwen3:1.7b for ollama, gemini-3.7-flash for gemini)")
    parser.add_argument("--base-url", default=None, help="Ollama base URL (default: http://localhost:11434)")
    parser.add_argument("--timeout", type=float, default=120.0, help="Per-request timeout in seconds")
    args = parser.parse_args()

    # Set default model per provider
    if args.provider == "gemini" and args.model == "qwen3:1.7b":
        args.model = "gemini-3.7-flash"
    elif args.provider == "ollama" and args.model == "gemini-3.7-flash":
        args.model = "qwen3:1.7b"

    mode = ExecutionMode(args.mode)

    if mode is ExecutionMode.LLM:
        llm_client = _create_llm_client(args)
        llm_config = LLMLoopConfig()
        runner = EvaluationRunner(args.eval_dir, llm_client=llm_client, llm_config=llm_config)
    else:
        runner = EvaluationRunner(args.eval_dir)

    report = runner.run(args.suite, mode)
    output = Path(args.output_dir) / f"{report.run_id}.json"
    serialize_report(report, output)
    print(f"run_id={report.run_id} cases={len(report.cases)} output={output}")
    print(report.aggregate())


if __name__ == "__main__":
    main()
