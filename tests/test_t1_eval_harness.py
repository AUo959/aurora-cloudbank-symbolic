"""Tests for the T1 model eval harness (work order ORIONCORE #90)."""

import json
from types import SimpleNamespace

import pytest

from modules.ai_core.t1_eval import harness
from modules.ai_core.t1_eval.__main__ import main
from modules.ai_core.t1_eval.checks import extract_json, run_checks
from modules.ai_core.unified_ai_interface import AIModel, UnifiedAIInterface

pytestmark = [pytest.mark.unit, pytest.mark.ai]

PRICES = {"gpt-6.1-sol": 0.010, "gpt-6-astra": 0.050, "claude-opus-5": 0.025, "claude-sonnet-5": 0.010}

CANDIDATES = [AIModel.CLAUDE_OPUS_5_6, AIModel.CLAUDE_SONNET_5_6, AIModel.GPT_6_2_SOL, AIModel.GPT_6_3_ASTRA]


@pytest.fixture
def task_set():
    """Load the shipped task set."""
    return harness.load_tasks()


def _reference_records(task_set, model="gpt-6.1-sol"):
    """Records that replay each task's reference answer."""
    return [
        {
            "task_id": t.id,
            "model": model,
            "model_used": model,
            "success": True,
            "error": None,
            "content": t.reference_response,
            "function_calls": t.reference_function_calls,
            "input_tokens": 100,
            "output_tokens": 50,
            "latency_ms": 10.0,
        }
        for t in task_set.tasks
    ]


class FakeInterface:
    """Stands in for UnifiedAIInterface and records each request."""

    def __init__(self):
        """Start with no requests and the shipped catalog."""
        self.requests = []
        self.CAPABILITIES = UnifiedAIInterface.CAPABILITIES

    async def execute_request(self, request, task_type="general"):
        """Return a fixed JSON reply on the requested model."""
        self.requests.append(request)
        return SimpleNamespace(
            content='{"layer": "L2"}',
            model_used=request.model_preference,
            success=True,
            error=None,
            function_calls=None,
            latency_ms=5.0,
            metadata={"input_tokens": 100, "output_tokens": 20},
        )


def test_shipped_task_set_loads_and_references_pass(task_set):
    """Every shipped task's reference answer passes its own checks."""
    categories = {t.category for t in task_set.tasks}
    assert len(task_set.tasks) == 8
    assert categories == {"canon_drift", "invariant_adherence", "structured_output", "tool_call"}


def test_duplicate_ids_rejected(tmp_path):
    """A task set with a repeated id does not load."""
    data = json.loads(harness.TASKS_PATH.read_text())
    data["tasks"].append(data["tasks"][0])
    path = tmp_path / "tasks.json"
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="Duplicate"):
        harness.load_tasks(path)


def test_broken_reference_rejected(tmp_path):
    """A task whose reference fails its checks does not load."""
    data = json.loads(harness.TASKS_PATH.read_text())
    data["tasks"][0]["reference_response"] = '{"size_tier": "large"}'
    path = tmp_path / "tasks.json"
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="reference"):
        harness.load_tasks(path)


def test_extract_json_handles_fences_and_prose():
    """JSON inside code fences or after prose is found; non-objects are not."""
    assert extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('Sure: {"a": {"b": 2}} done') == {"a": {"b": 2}}
    assert extract_json("no json here") is None
    assert extract_json("[1, 2]") is None


def test_checks_cover_each_type():
    """Each check type passes and fails on the right inputs."""
    checks = [
        {"type": "json_field_equals", "path": "x", "value": "UNKNOWN"},
        {"type": "json_field_contains", "path": "y", "value": "carrier"},
        {"type": "json_number_between", "path": "z.w", "low": 0.0, "high": 1.0},
        {"type": "tool_called", "name": "lookup", "args": {"id": "A"}},
    ]
    calls = [{"function": {"name": "lookup", "arguments": '{"id": "A"}'}}]
    good = run_checks(checks, '{"x": "UNKNOWN", "y": "Special Carrier", "z": {"w": 0.5}}', calls)
    bad = run_checks(checks, '{"x": "unknown", "y": "frigate", "z": {"w": true}}', None)
    assert [r["passed"] for r in good] == [True, True, True, True]
    assert [r["passed"] for r in bad] == [False, False, False, False]


def test_every_available_model_has_an_output_price(task_set):
    """The shipped price table lets every model the providers offer be planned and capped."""
    models = [m for m, caps in UnifiedAIInterface.CAPABILITIES.items() if caps.available]
    assert set(CANDIDATES) <= set(models)
    rows = harness.plan(task_set, models)["models"]
    assert [r["model"] for r in rows if not r["output_price_known"]] == []


def test_plan_marks_unknown_output_price(task_set):
    """Plan gives a worst case only where the output price is known."""
    prices = {**PRICES, "claude-sonnet-5": None}
    result = harness.plan(task_set, [AIModel.GPT_6_1_SOL, AIModel.CLAUDE_SONNET_5], output_prices=prices)
    sol, sonnet = result["models"]
    assert sol["worst_case_usd"] > sol["input_usd"] > 0
    assert sonnet["output_price_known"] is False
    assert sonnet["worst_case_usd"] is None


def test_score_reference_records_all_pass(task_set):
    """Replaying the references scores 8/8 with a cost per success."""
    summary = harness.score(task_set, _reference_records(task_set))["models"][0]
    assert summary["passed"] == 8
    assert summary["failed_tasks"] == []
    assert summary["cost_per_success_usd"] > 0


def test_score_counts_fallback_and_missing_as_failed(task_set):
    """A reply from another model, or a missing task, fails."""
    records = _reference_records(task_set)
    records[0]["model_used"] = "claude-sonnet-5"
    records.pop()
    summary = harness.score(task_set, records)["models"][0]
    assert summary["passed"] == 6
    assert task_set.tasks[0].id in summary["failed_tasks"]
    assert task_set.tasks[-1].id in summary["failed_tasks"]


async def test_run_refuses_without_spend_approval(task_set):
    """A live run needs allow_spend, a positive cap and known prices."""
    fake = FakeInterface()
    with pytest.raises(PermissionError):
        await harness.run(task_set, [AIModel.GPT_6_1_SOL], fake, max_usd=1.0)
    with pytest.raises(ValueError, match="max_usd"):
        await harness.run(task_set, [AIModel.GPT_6_1_SOL], fake, allow_spend=True)
    with pytest.raises(ValueError, match="UNKNOWN"):
        await harness.run(
            task_set, [AIModel.CLAUDE_SONNET_5], fake, allow_spend=True, max_usd=1.0, output_prices={}
        )
    assert fake.requests == []


async def test_run_pins_model_and_stops_at_cap(task_set):
    """Each request pins one model with no fallback, and the cap stops the run early."""
    fake = FakeInterface()
    result = await harness.run(
        task_set,
        [AIModel.GPT_6_1_SOL],
        fake,
        allow_spend=True,
        max_usd=0.022,
        output_prices=PRICES,
    )
    assert result["stopped_at_cap"] is True
    assert 0 < len(result["records"]) < len(task_set.tasks)
    assert all(r.fallback_chain == [AIModel.GPT_6_1_SOL] for r in fake.requests)
    assert all(r.max_tokens >= harness.DEFAULT_MAX_TOKENS_FLOOR for r in fake.requests)
    assert result["spent_usd"] <= 0.022


def test_write_records_never_overwrites(tmp_path, task_set):
    """Responses files are write-once."""
    path = tmp_path / "responses.jsonl"
    harness.write_records(path, _reference_records(task_set))
    assert len(harness.read_records(path)) == 8
    with pytest.raises(FileExistsError):
        harness.write_records(path, [])


@pytest.mark.parametrize("target", ["taken.jsonl", "missing/responses.jsonl"])
def test_cli_run_checks_the_destination_before_any_call(tmp_path, monkeypatch, target):
    """An unusable responses path stops the run before it can spend money."""
    (tmp_path / "taken.jsonl").write_text("", encoding="utf-8")
    monkeypatch.setattr(harness, "run", lambda *_args, **_kwargs: pytest.fail("a billed run was started"))
    with pytest.raises((FileExistsError, FileNotFoundError)):
        main(["run", "--allow-spend", "--max-usd", "1", "--responses", str(tmp_path / target)])


def test_cli_run_refuses_a_missing_provider_key(tmp_path, monkeypatch):
    """A run that could only fail authentication stops before it writes a file of false failures."""
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(harness, "run", lambda *_args, **_kwargs: pytest.fail("a billed run was started"))
    target = tmp_path / "responses.jsonl"
    with pytest.raises(SystemExit, match="ANTHROPIC_API_KEY"):
        main(["run", "--model", "claude-opus-5", "--allow-spend", "--max-usd", "1", "--responses", str(target)])
    assert not target.exists()


def test_cli_run_enables_a_candidate_only_on_its_own_interface(tmp_path, monkeypatch):
    """A candidate that is not routed can be scored without changing what live traffic may use."""
    seen = []

    async def fake_run(_task_set, models, interface, **kwargs):
        seen.append((interface.CAPABILITIES[models[0]].routable, kwargs["effort"]))
        return {"records": [], "spent_usd": 0.0, "stopped_at_cap": False}

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-value")
    monkeypatch.setattr(harness, "run", fake_run)
    target = tmp_path / "responses.jsonl"
    argv = ["run", "--model", "claude-opus-5-6", "--allow-spend", "--max-usd", "1", "--responses", str(target)]
    assert main([*argv, "--effort", "high"]) == 0
    assert seen == [(True, "high")]
    assert not UnifiedAIInterface.CAPABILITIES[AIModel.CLAUDE_OPUS_5_6].routable


async def test_run_refuses_an_interface_that_would_answer_with_another_model(task_set):
    """Model selection skips a gated model, so a run must not start until it is enabled."""
    fake = FakeInterface()
    with pytest.raises(ValueError, match="claude-opus-5-6"):
        await harness.run(task_set, [AIModel.CLAUDE_OPUS_5_6], fake, allow_spend=True, max_usd=1.0)
    with pytest.raises(ValueError, match="not available"):
        await harness.run(
            task_set, [AIModel.GPT_4O], fake, allow_spend=True, max_usd=1.0, output_prices={"gpt-4o": 0.01}
        )
    assert fake.requests == []


async def test_run_sends_and_records_the_same_effort_for_every_model(task_set):
    """Scores are only comparable when each record says how hard the model was asked to think."""
    fake = FakeInterface()
    models = [AIModel.CLAUDE_OPUS_5, AIModel.GPT_6_1_SOL]
    result = await harness.run(task_set, models, fake, allow_spend=True, max_usd=5.0)
    assert {r.reasoning_effort for r in fake.requests} == {"medium"}
    assert {(r["model"], r["reasoning_effort"]) for r in result["records"]} == {
        ("claude-opus-5", "medium"),
        ("gpt-6.1-sol", "medium"),
    }


def test_the_spend_guard_counts_dense_text_as_one_token_per_byte(task_set):
    """Digits and non-English text can cost far more than one token per four characters."""
    dense = task_set.tasks[0].model_copy(update={"prompt": "\u8ed2" * 1000, "system_prompt": ""})
    assert harness.max_input_tokens(dense) >= 3000
    assert harness.max_input_tokens(dense) > 4 * harness.estimate_input_tokens(dense)


def test_cli_plan_and_score(tmp_path, task_set, capsys):
    """The CLI prints JSON for plan and score."""
    path = tmp_path / "responses.jsonl"
    harness.write_records(path, _reference_records(task_set))
    assert main(["plan", "--model", "gpt-6.1-sol"]) == 0
    assert json.loads(capsys.readouterr().out)["models"][0]["model"] == "gpt-6.1-sol"
    assert main(["score", "--responses", str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["models"][0]["passed"] == 8
