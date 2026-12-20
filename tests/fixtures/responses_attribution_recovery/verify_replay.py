"""Replay synthetic attribution vectors against the checksum-pinned archived harness."""

import argparse
import asyncio
import hashlib
import json
import pathlib
import sys
import types
from unittest.mock import AsyncMock

def no_network(event, args):
    blocked = {
        "socket.connect", "socket.getaddrinfo", "socket.gethostbyname",
        "socket.gethostbyaddr", "socket.sendto",
    }
    if event in blocked:
        raise AssertionError("unexpected network use: " + event)

def ns(obj):
    if isinstance(obj, list):
        return [ns(x) for x in obj]
    if isinstance(obj, dict):
        return types.SimpleNamespace(**{k: ns(v) for k, v in obj.items()})
    return obj

async def replay_case(harness, fixture, case):
    expected = case["expect"]
    endpoint = types.SimpleNamespace(create=AsyncMock(side_effect=[
        types.SimpleNamespace(id=f"mock-{i}", output=ns(items), status="completed", usage=None)
        for i, items in enumerate(case["frames"])]))
    unused = AsyncMock()
    client = types.SimpleNamespace(beta=types.SimpleNamespace(responses=endpoint),
        responses=types.SimpleNamespace(create=unused),close=AsyncMock())
    receipt = await harness.run(
        case["id"], fixture["source"]["revision"], "Review fixture",
        fixture["snapshot"], harness.Config(enabled=True), lambda: client,
    )
    for field in ("status","findings","validation","candidate_deltas","error"):
        if field in expected:
            assert receipt[field] == expected[field], (case["id"],field,receipt)
    if "tool_count" in expected:
        assert len(receipt["tool_calls"]) == expected["tool_count"]
    if "tool_agent" in expected:
        assert receipt["tool_calls"][0]["agent"] == expected["tool_agent"]
        continuation = endpoint.create.call_args.kwargs["input"][-1]
        assert continuation["agent"]["agent_name"] == expected["tool_agent"]
        assert continuation["call_id"] == expected["tool_call_id"]
    if "agent_event_ids" in expected:
        assert [e["call_id"] for e in receipt["agent_events"]] == expected["agent_event_ids"]
    for omitted in expected.get("omit_receipt",[]):
        assert omitted not in json.dumps(receipt), (case["id"], omitted)
    unused.assert_not_awaited()
    client.close.assert_awaited_once()
    print(case["id"], "PASS")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=pathlib.Path, help="Pinned archived harness source")
    archive = parser.parse_args().archive.read_bytes()
    sha256 = "cd20d4ac127fe6aed994e8e8460fb66e95b9eddac1b73d08fdd151cc11fd8976"
    if hashlib.sha256(archive).hexdigest() != sha256:
        parser.error("archive does not match the pinned source digest")
    sys.addaudithook(no_network)
    harness = types.ModuleType("archived_harness")
    sys.modules[harness.__name__] = harness
    exec(compile(archive, "archived_harness.py", "exec"), harness.__dict__)
    fixture_path = pathlib.Path(__file__).with_name("responses_attribution.json")
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    if not fixture["cases"] or fixture["schema_version"] != 1:
        parser.error("unsupported or empty fixture")

    async def replay():
        for case in fixture["cases"]:
            await replay_case(harness, fixture, case)

    asyncio.run(replay())


if __name__ == "__main__":
    main()
