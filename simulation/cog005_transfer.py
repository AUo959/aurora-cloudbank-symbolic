"""COG-005. Offline diagnostic transfer from delivered L1 practice evidence.

Run from CloudBank with python -m simulation.cog005_transfer.
No provider, live-state access, autonomous command or canon publication.
"""
from __future__ import annotations

import json
import random
import statistics
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

SIM = str(Path(__file__).resolve().parent)
if SIM not in sys.path:
    sys.path.insert(0, SIM)

from l1_runtime import OrionL1Runtime  # noqa: E402

REVISION = "f5ea15bcaea26bb702be75a6a53103989abac0fb"
CHECKS = ("clock", "buffer", "link")
TAG = "COG005/practice/v1 "
ACTOR = "CMD_002"
Vector = tuple[float, ...]


@dataclass(frozen=True)
class Case:
    readings: Vector
    fault: str


def instruments(seed: int, count: int, shifted: bool = False) -> list[Case]:
    """Matched pairs use the same faults and noise with a rotated sensor harness."""
    rng = random.Random(seed)
    cases = []
    for _ in range(count):
        faults = list(range(len(CHECKS)))
        rng.shuffle(faults)
        for fault in faults:
            signals = [rng.gauss(0, 0.8) for _ in CHECKS]
            signals[(fault + int(shifted)) % len(CHECKS)] += rng.uniform(0.8, 2.4)
            cases.append(Case(tuple(round(x, 4) for x in signals), CHECKS[fault]))
    return cases


def unrelated(cases: list[Case], seed: int) -> list[Case]:
    """Negative control retaining workload, sensor values and fault frequencies."""
    labels = [case.fault for case in cases]
    random.Random(seed).shuffle(labels)
    return [Case(case.readings, label) for case, label in zip(cases, labels)]


def learn(history: list[Case]) -> tuple[Vector, ...]:
    """One prototype per confirmed fault, without a predefined sensor mapping."""
    groups = [[c.readings for c in history if c.fault == label] for label in CHECKS]
    if any(not group for group in groups):
        raise ValueError("incomplete practice history")
    return tuple(tuple(statistics.mean(column) for column in zip(*group)) for group in groups)


def choose(model: tuple[Vector, ...], readings: Vector) -> str:
    distances = [sum((x - y) ** 2 for x, y in zip(readings, center)) for center in model]
    return CHECKS[distances.index(min(distances))]


def practice(history: list[Case], actor: str = ACTOR) -> tuple[Vector, ...]:
    """Use direct receipts and recover a run-scoped learned model after restart."""
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        runtime = OrionL1Runtime()
        state = runtime.init_run(cloudbank_revision=REVISION, seed=42, run_root=root)
        run_id = state.manifest.run_id
        batch = [[case.readings, case.fault] for case in history]
        message = runtime.send_communication(TAG + json.dumps(batch), target=actor)["message"]

        def receipts(current):
            return [item for item in current.character_knowledge.get(actor, [])
                    if item.epistemic_class == "testimony"
                    and item.subject == "communication:" + message["message_id"]
                    and item.value["target"] == actor]

        runtime = OrionL1Runtime()
        state = runtime.load_run(run_id, run_root=root)
        if receipts(state):
            raise ValueError("practice available before delivery")
        runtime.advance(elapsed_minutes=1)
        learner = OrionL1Runtime()
        restored = learner.load_run(run_id, run_root=root)
        (receipt,) = receipts(restored)
        if receipt != receipts(state)[0]:
            raise ValueError("practice receipt changed across restart")
        payload = receipt.value["content"]
        if not payload.startswith(TAG):
            raise ValueError("unexpected practice evidence")
        evidence = [Case(tuple(xs), label) for xs, label in json.loads(payload[len(TAG):])]
        model = learn(evidence)
        # A practice-only diagnostic, not a calibrated probability or personnel score.
        hits = sum(
            choose(learn(evidence[:i] + evidence[i + 1:]), case.readings) == case.fault
            for i, case in enumerate(evidence)
        )
        belief = learner.record_character_belief(
            actor, "cog005.diagnostic_centers.v1", [list(row) for row in model],
            confidence=hits / len(evidence), provenance=receipt.record_id,
        )
        final = OrionL1Runtime().load_run(run_id, run_root=root)
        (saved,) = [
            item for item in final.character_knowledge[actor] if item.record_id == belief.record_id
        ]
        if saved != belief or saved.provenance != receipt.record_id:
            raise ValueError("learned model or lineage changed across restart")
        return tuple(tuple(row) for row in saved.value)


def decisions(model: tuple[Vector, ...], cases: list[Case]) -> list[str]:
    return [choose(model, case.readings) for case in cases]


def trial(seed: int) -> dict[str, int]:
    # Distinct streams for practice, evaluation and the shuffled-label control.
    start = 10 * seed
    initial = instruments(start, 8)
    shifted = instruments(start, 8, shifted=True)
    normal_test = instruments(start + 1, 16)
    shifted_test = instruments(start + 1, 16, shifted=True)
    normal = practice(initial)
    alternate = practice(shifted)
    control = practice(unrelated(initial, start + 2))
    repeated = practice(initial)
    label_swap = practice(initial, actor="CMD_001")

    def score(model, cases):
        return sum(p == c.fault for p, c in zip(decisions(model, cases), cases))

    def differences(first, second):
        return sum(
            a != b for a, b in zip(decisions(first, normal_test), decisions(second, normal_test))
        )

    return {
        "cases": len(normal_test),
        "known_wiring": sum(
            CHECKS[c.readings.index(max(c.readings))] == c.fault for c in normal_test
        ),
        "matched": score(normal, normal_test),
        "mismatched": score(alternate, normal_test),
        "shuffled": score(control, normal_test),
        "matched_rotated": score(alternate, shifted_test),
        "mismatched_rotated": score(normal, shifted_test),
        "history_changes": differences(normal, alternate),
        "repeat_changes": differences(normal, repeated),
        "recipient_changes": differences(normal, label_swap),
    }


def run():
    rows = [trial(seed) for seed in range(1, 13)]
    return {"seeds": list(range(1, 13)), "trials": rows,
            "totals": {key: sum(row[key] for row in rows) for key in rows[0]}}


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
