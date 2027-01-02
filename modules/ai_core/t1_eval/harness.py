"""T1 model eval harness: plan, run and score a fixed Aurora task set across catalog models.

Work order ORIONCORE #90 requires representative Aurora tasks to be scored across the
available catalog models before any default routing changes. This module has three steps:

* ``plan``  -- offline. Estimates tokens and worst-case cost per model. No network.
* ``run``   -- live and billed. Refuses unless ``allow_spend`` is set and every model has a
  known output price, and stops before a call could push spend past ``max_usd``. Every model
  gets the same named reasoning effort; the word does not mean equal thinking across providers.
* ``score`` -- offline. Scores a recorded responses file with deterministic checks.

Nothing here changes routing, the catalog or any default. Results go into a dated receipt.
"""

import json
import math
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from modules.ai_core.t1_eval.checks import CHECKS, run_checks
from modules.ai_core.unified_ai_interface import AIModel, AIRequest, UnifiedAIInterface

TASKS_PATH = Path(__file__).with_name("tasks_v0_1.json")
DEFAULT_MAX_TOKENS_FLOOR = 2048
# Allowances for the message framing and tool instructions a provider adds and bills. They only guard the
# spend cap, so they are set well above what is expected.
MESSAGE_OVERHEAD_TOKENS = 100
TOOL_OVERHEAD_TOKENS = 1000
DEFAULT_EFFORT = "medium"  # What the interface already sends GPT; accepted by every catalog model.

# Output prices per 1K tokens. The catalog records only the input price, so output prices
# live here with their source. None means UNKNOWN: plan reports a lower bound and run refuses
# the model unless the caller supplies a price.
OUTPUT_PRICE_PER_1K: Dict[str, Optional[float]] = {
    "gpt-6.1-sol": 0.010,  # $10 / 1M, short-context Standard; ORIONCORE #90 comment 2026-10-04
    "gpt-6-astra": 0.050,  # $50 / 1M, short-context Standard; ORIONCORE #90 body 2026-09-26
    # Read 2027-01-02 at https://developers.openai.com/api/docs/pricing, short-context Standard
    "gpt-6.2-sol": 0.010,  # $10 / 1M
    "gpt-6.3-astra": 0.040,  # $40 / 1M
    # Read 2027-01-02 at https://platform.claude.com/docs/en/about-claude/pricing
    "claude-opus-5-6": 0.020,  # $20 / 1M
    "claude-sonnet-5-6": 0.010,  # $10 / 1M
    "claude-opus-5": 0.025,  # $25 / 1M
    "claude-sonnet-5": 0.010,  # $10 / 1M
}

Category = Literal["canon_drift", "invariant_adherence", "structured_output", "tool_call"]


class EvalTask(BaseModel):
    """One task in the T1 eval set."""

    model_config = ConfigDict(extra="forbid")

    id: str
    category: Category
    task_type: Literal["reasoning", "code_generation", "mathematical", "general"]
    system_prompt: str
    prompt: str
    max_tokens: int = Field(ge=1, le=8192)
    checks: List[Dict[str, Any]] = Field(min_length=1)
    functions: Optional[List[Dict[str, Any]]] = None
    reference_response: str = ""
    reference_function_calls: Optional[List[Dict[str, Any]]] = None


class TaskSet(BaseModel):
    """A versioned task set file."""

    model_config = ConfigDict(extra="forbid")

    task_set: str
    version: str
    created: str
    work_order: str
    note: str = ""
    tasks: List[EvalTask] = Field(min_length=1)


def _validate_task(task: EvalTask) -> None:
    """Refuse a task with an unknown check type or a reference answer that fails its checks."""
    unknown = [c.get("type") for c in task.checks if c.get("type") not in CHECKS]
    if unknown:
        raise ValueError(f"{task.id}: unknown check types {unknown}")
    results = run_checks(task.checks, task.reference_response, task.reference_function_calls)
    if not all(r["passed"] for r in results):
        raise ValueError(f"{task.id}: reference answer fails its own checks")


def load_tasks(path: Path = TASKS_PATH) -> TaskSet:
    """Load a task set and verify ids are unique, check types exist, and references pass."""
    task_set = TaskSet.model_validate_json(Path(path).read_text(encoding="utf-8"))
    ids = [task.id for task in task_set.tasks]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate task ids in task set")
    for task in task_set.tasks:
        _validate_task(task)
    return task_set


def _price(model: AIModel, output_prices: Dict[str, Optional[float]]) -> Dict[str, Optional[float]]:
    """Return input and output price per 1K tokens for a model."""
    caps = UnifiedAIInterface.CAPABILITIES[model]
    return {"input": caps.cost_per_1k_tokens, "output": output_prices.get(model.value)}


def estimate_input_tokens(task: EvalTask) -> int:
    """Estimate prompt tokens at four characters per token (upper-leaning heuristic)."""
    text = task.system_prompt + task.prompt + json.dumps(task.functions or [])
    return math.ceil(len(text) / 4)


def max_input_tokens(task: EvalTask) -> int:
    """Return a ceiling on billed prompt tokens: one per UTF-8 byte, plus what providers add for messages and tools."""
    text = task.system_prompt + task.prompt + json.dumps(task.functions or [], ensure_ascii=False)
    overhead = MESSAGE_OVERHEAD_TOKENS + (TOOL_OVERHEAD_TOKENS if task.functions else 0)
    return len(text.encode("utf-8")) + overhead


def effective_max_tokens(task: EvalTask, floor: int) -> int:
    """Raise small task caps so reasoning models are not cut off mid-thought."""
    return max(task.max_tokens, floor)


def plan(
    task_set: TaskSet,
    models: Iterable[AIModel],
    floor: int = DEFAULT_MAX_TOKENS_FLOOR,
    output_prices: Optional[Dict[str, Optional[float]]] = None,
) -> Dict[str, Any]:
    """Estimate worst-case tokens and cost per model without calling any provider."""
    prices_table = output_prices if output_prices is not None else OUTPUT_PRICE_PER_1K
    in_tokens = sum(estimate_input_tokens(t) for t in task_set.tasks)
    out_tokens = sum(effective_max_tokens(t, floor) for t in task_set.tasks)
    rows = []
    for model in models:
        caps = UnifiedAIInterface.CAPABILITIES[model]
        prices = _price(model, prices_table)
        input_usd = in_tokens / 1000 * prices["input"]
        output_usd = None if prices["output"] is None else out_tokens / 1000 * prices["output"]
        rows.append(
            {
                "model": model.value,
                "routable": caps.routable,
                "input_tokens_est": in_tokens,
                "output_tokens_max": out_tokens,
                "input_usd": round(input_usd, 6),
                "output_usd_max": None if output_usd is None else round(output_usd, 6),
                "worst_case_usd": None if output_usd is None else round(input_usd + output_usd, 6),
                "output_price_known": prices["output"] is not None,
            }
        )
    return {"task_set": task_set.version, "tasks": len(task_set.tasks), "max_tokens_floor": floor, "models": rows}


def _record(task: EvalTask, model: AIModel, response: Any, effort: str) -> Dict[str, Any]:
    """Build one responses-file record from a provider response."""
    meta = getattr(response, "metadata", {}) or {}
    return {
        "task_id": task.id,
        "model": model.value,
        "reasoning_effort": effort,
        "model_used": getattr(response.model_used, "value", str(response.model_used)),
        "success": bool(response.success),
        "error": response.error,
        "content": response.content,
        "function_calls": response.function_calls,
        "input_tokens": int(meta.get("input_tokens", 0) or 0),
        "output_tokens": int(meta.get("output_tokens", 0) or 0),
        "latency_ms": float(response.latency_ms),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def record_cost(record: Dict[str, Any], output_prices: Dict[str, Optional[float]]) -> Optional[float]:
    """Return a record's billed cost in USD, or None when a price is UNKNOWN."""
    prices = _price(AIModel(record["model"]), output_prices)
    if prices["output"] is None:
        return None
    return record["input_tokens"] / 1000 * prices["input"] + record["output_tokens"] / 1000 * prices["output"]


def _worst_case_call(task: EvalTask, prices: Dict[str, Optional[float]], floor: int) -> float:
    """Upper bound on one call's cost."""
    in_cost = max_input_tokens(task) / 1000 * prices["input"]
    return in_cost + effective_max_tokens(task, floor) / 1000 * (prices["output"] or 0.0)


def _check_models_runnable(models: List[AIModel], prices_table: Dict) -> None:
    """Refuse models with an UNKNOWN output price or that the provider does not offer."""
    unknown = [m.value for m in models if prices_table.get(m.value) is None]
    if unknown:
        raise ValueError(f"Output price UNKNOWN for {unknown}; supply output_prices before a live run")
    blocked = [m.value for m in models if not UnifiedAIInterface.CAPABILITIES[m].available]
    if blocked:
        raise ValueError(f"Models not available from the provider: {blocked}")


def _check_interface_routes(interface: UnifiedAIInterface, models: List[AIModel]) -> None:
    """Refuse an interface that would quietly answer with a different, billed model."""
    gated = [m.value for m in models if not interface.CAPABILITIES[m].routable]
    if gated:
        raise ValueError(f"Enable {gated} on the run's own interface first")


def _check_run_allowed(models: List[AIModel], allow_spend: bool, max_usd: float, prices_table: Dict) -> None:
    """Refuse a live run that lacks explicit spend approval, a cap, or known prices."""
    if not allow_spend:
        raise PermissionError("Live T1 eval is billed; pass allow_spend=True only with the owner's spend approval")
    if max_usd <= 0:
        raise ValueError("max_usd must be positive")
    _check_models_runnable(models, prices_table)


async def run(
    task_set: TaskSet,
    models: List[AIModel],
    interface: UnifiedAIInterface,
    *,
    allow_spend: bool = False,
    max_usd: float = 0.0,
    floor: int = DEFAULT_MAX_TOKENS_FLOOR,
    effort: str = DEFAULT_EFFORT,
    output_prices: Optional[Dict[str, Optional[float]]] = None,
) -> Dict[str, Any]:
    """Call each model on each task once, with no fallback, stopping before the spend cap."""
    prices_table = output_prices if output_prices is not None else OUTPUT_PRICE_PER_1K
    _check_run_allowed(models, allow_spend, max_usd, prices_table)
    _check_interface_routes(interface, models)
    records: List[Dict[str, Any]] = []
    spent = 0.0
    for model in models:
        prices = _price(model, prices_table)
        for task in task_set.tasks:
            if spent + _worst_case_call(task, prices, floor) > max_usd:
                return {"records": records, "spent_usd": round(spent, 6), "stopped_at_cap": True}
            request = AIRequest(
                prompt=task.prompt,
                system_prompt=task.system_prompt,
                max_tokens=effective_max_tokens(task, floor),
                model_preference=model,
                fallback_chain=[model],  # a failed call must not be retried on another model
                functions=task.functions,
                reasoning_effort=effort,
                context_tag=f"t1_eval_{task_set.version}_{task.id}",
            )
            response = await interface.execute_request(request, task.task_type)
            record = _record(task, model, response, effort)
            spent += record_cost(record, prices_table) or 0.0
            records.append(record)
    return {"records": records, "spent_usd": round(spent, 6), "stopped_at_cap": False}


def _score_record(task: EvalTask, record: Dict[str, Any]) -> bool:
    """A record passes when the call succeeded on the requested model and every check passes."""
    if not record.get("success") or record.get("model_used") != record.get("model"):
        return False
    results = run_checks(task.checks, record.get("content") or "", record.get("function_calls"))
    return all(r["passed"] for r in results)


def _total_cost(rows: List[Dict[str, Any]], output_prices: Dict) -> Optional[float]:
    """Sum billed cost over rows, or None when any price is UNKNOWN."""
    costs = [record_cost(r["record"], output_prices) for r in rows]
    if any(c is None for c in costs):
        return None
    return sum(costs)


def _by_category(rows: List[Dict[str, Any]]) -> Dict[str, str]:
    """Return passed/total per category."""
    tally: Dict[str, List[int]] = {}
    for r in rows:
        counts = tally.setdefault(r["category"], [0, 0])
        counts[0] += int(r["passed"])
        counts[1] += 1
    return {k: f"{v[0]}/{v[1]}" for k, v in sorted(tally.items())}


def _round_or_none(value: Optional[float], digits: int = 6) -> Optional[float]:
    """Round a value that may be UNKNOWN."""
    return None if value is None else round(value, digits)


def _ratio(numerator: float, denominator: float, digits: int) -> float:
    """Divide, returning 0.0 for an empty denominator."""
    return round(numerator / denominator, digits) if denominator else 0.0


def _per_success(cost: Optional[float], passed: int) -> Optional[float]:
    """Cost per passing task, or None when cost is UNKNOWN or nothing passed."""
    if cost is None or not passed:
        return None
    return cost / passed


def _failed(rows: List[Dict[str, Any]]) -> List[str]:
    """Sorted ids of failing tasks."""
    return sorted(r["task_id"] for r in rows if not r["passed"])


def _summarize(model: str, rows: List[Dict[str, Any]], output_prices: Dict) -> Dict[str, Any]:
    """Aggregate one model's scored rows."""
    passed = len(rows) - len(_failed(rows))
    cost = _total_cost(rows, output_prices)
    per_success = _per_success(cost, passed)
    return {
        "model": model,
        "tasks": len(rows),
        "passed": passed,
        "pass_rate": _ratio(passed, len(rows), 4),
        "by_category": _by_category(rows),
        "failed_tasks": _failed(rows),
        "input_tokens": sum(r["record"]["input_tokens"] for r in rows),
        "output_tokens": sum(r["record"]["output_tokens"] for r in rows),
        "mean_latency_ms": _ratio(sum(r["record"]["latency_ms"] for r in rows), len(rows), 1),
        "cost_usd": _round_or_none(cost),
        "cost_per_success_usd": _round_or_none(per_success),
    }


def score(
    task_set: TaskSet,
    records: List[Dict[str, Any]],
    output_prices: Optional[Dict[str, Optional[float]]] = None,
) -> Dict[str, Any]:
    """Score recorded responses per model; a task missing from the file counts as failed."""
    prices_table = output_prices if output_prices is not None else OUTPUT_PRICE_PER_1K
    by_key = {(r["model"], r["task_id"]): r for r in records}
    summaries = []
    for model in sorted({r["model"] for r in records}):
        rows = []
        for task in task_set.tasks:
            record = by_key.get((model, task.id))
            if record is None:
                record = {
                    "model": model,
                    "task_id": task.id,
                    "success": False,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "latency_ms": 0.0,
                }
            rows.append(
                {"task_id": task.id, "category": task.category, "record": record, "passed": _score_record(task, record)}
            )
        summaries.append(_summarize(model, rows, prices_table))
    return {"task_set": task_set.version, "tasks": len(task_set.tasks), "models": summaries}


def read_records(path: Path) -> List[Dict[str, Any]]:
    """Read a JSONL responses file."""
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def check_responses_target(path: Path) -> None:
    """Refuse a responses path that cannot be written, before any billed call is made."""
    target = Path(path)
    if target.exists():
        raise FileExistsError(f"{target} exists; responses files are never overwritten")
    if not (target.parent.is_dir() and os.access(target.parent, os.W_OK)):
        raise FileNotFoundError(f"{target.parent} is not a writable directory")


def write_records(path: Path, records: List[Dict[str, Any]]) -> None:
    """Write records as JSONL, refusing to overwrite an existing file."""
    target = Path(path)
    check_responses_target(target)
    target.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in records), encoding="utf-8")
