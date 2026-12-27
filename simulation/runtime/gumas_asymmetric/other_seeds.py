"""Fight a recorded battle again on other seeds, to say what result was to be expected."""

from __future__ import annotations

import hashlib
import multiprocessing
import os
from datetime import datetime, timezone
from typing import Any, Mapping

from simulation.runtime.gumas_battle_record import what_happened
from simulation.runtime.gumas_run_expectation import build

from .run import run_meta, run_to_termination
from .scenario import resolve_asymmetric_inputs

Setup = tuple[str, Mapping[str, Any], str, Mapping[str, str]]  # CanonRec root, scenario, mode, doctrine overrides


def seeds_for(run_id: str, count: int) -> list[int]:
    """Return seeds fixed by the run's name, so nobody can pick them to suit a result."""
    names = (f"GUMAS-RUN-EXPECTATION|{run_id}|{index}" for index in range(1, count + 1))
    return [int.from_bytes(hashlib.sha256(name.encode("utf-8")).digest()[:8], "big") for name in names]


def measure(task: tuple[Setup, int]) -> dict[str, Any]:
    """Fight one battle that differs from the recorded one only in its seed, and measure it the same way."""
    (canonrec_root, scenario, mode, doctrine), seed = task
    inputs = resolve_asymmetric_inputs(
        canonrec_root, scenario, mode=mode, doctrine_overrides=doctrine, seed_u64=seed
    )
    return what_happened(run_meta(inputs, run_to_termination(inputs))["outcome"])["measured"]


def battle_expectation(
    record: Mapping[str, Any], setup: Setup, count: int, workers: int | None = None
) -> dict[str, Any]:
    """Fight *count* other battles and set down what they gave."""
    seeds = seeds_for(record["run_id"], count)
    with multiprocessing.get_context("spawn").Pool(workers or os.cpu_count()) as pool:
        others = pool.map(measure, [(setup, seed) for seed in seeds], chunksize=1)
    replay = record["replay"]
    return build(
        record, int(replay["inputs"]["seed_u64"]), dict(zip(seeds, others)),
        made_on=datetime.now(timezone.utc).date().isoformat(),
        made_by={
            **{name: replay[name] for name in ("repository", "commit", "clean")},
            "command": f"{replay['command']} --expect {count}",
        },
    )
