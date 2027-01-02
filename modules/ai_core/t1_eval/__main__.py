"""CLI for the T1 eval harness: ``python -m modules.ai_core.t1_eval plan|score|run``."""

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import List, Optional

from modules.ai_core.t1_eval import harness
from modules.ai_core.unified_ai_interface import REASONING_EFFORTS, AIModel, AIProvider, UnifiedAIInterface

KEY_VARS = {AIProvider.ANTHROPIC: "ANTHROPIC_API_KEY", AIProvider.OPENAI: "OPENAI_API_KEY"}


def _models(names: Optional[List[str]]) -> List[AIModel]:
    """Resolve model ids, defaulting to every model the providers offer, routed or not."""
    if names:
        return [AIModel(name) for name in names]
    return [m for m, caps in UnifiedAIInterface.CAPABILITIES.items() if caps.available]


def _live_interface(models: List[AIModel]) -> UnifiedAIInterface:
    """Build the interface with keys from the environment, refusing a model whose provider key is missing."""
    needed = {KEY_VARS[UnifiedAIInterface.CAPABILITIES[model].provider] for model in models}
    missing = sorted(name for name in needed if not os.environ.get(name))
    if missing:
        raise SystemExit(f"run needs {', '.join(missing)}; without it every call would be scored as a failure")
    interface = UnifiedAIInterface()
    for model in models:
        interface.enable_model(model)  # this instance only; live routing keeps its own table
    return interface


def _parser() -> argparse.ArgumentParser:
    """Build the argument parser."""
    parser = argparse.ArgumentParser(prog="python -m modules.ai_core.t1_eval", description=__doc__)
    parser.add_argument("command", choices=["plan", "score", "run"])
    parser.add_argument("--tasks", type=Path, default=harness.TASKS_PATH)
    parser.add_argument("--model", action="append", dest="models", help="catalog model id; repeatable")
    parser.add_argument("--responses", type=Path, help="JSONL responses file (score reads, run writes)")
    parser.add_argument("--floor", type=int, default=harness.DEFAULT_MAX_TOKENS_FLOOR)
    parser.add_argument("--effort", choices=sorted(REASONING_EFFORTS), default=harness.DEFAULT_EFFORT)
    parser.add_argument("--allow-spend", action="store_true", help="live run only, with the owner's approval")
    parser.add_argument("--max-usd", type=float, default=0.0)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    """Run one harness command and print its JSON result."""
    args = _parser().parse_args(argv)
    task_set = harness.load_tasks(args.tasks)
    if args.command == "plan":
        result = harness.plan(task_set, _models(args.models), args.floor)
    elif args.command == "score":
        if not args.responses:
            raise SystemExit("score needs --responses")
        result = harness.score(task_set, harness.read_records(args.responses))
    else:
        if not args.responses:
            raise SystemExit("run needs --responses")
        harness.check_responses_target(args.responses)
        models = _models(args.models)
        result = asyncio.run(
            harness.run(
                task_set,
                models,
                _live_interface(models),
                allow_spend=args.allow_spend,
                max_usd=args.max_usd,
                floor=args.floor,
                effort=args.effort,
            )
        )
        harness.write_records(args.responses, result.pop("records"))
    json.dump(result, sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
