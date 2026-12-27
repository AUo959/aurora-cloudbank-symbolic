"""Run one asymmetric GUMAS battle and write its run_meta.json and run_record.json.

The run record is the short account Aurora reads. ``--publish`` also puts it in
``simulation/runs/gumas/records/``; it reaches Aurora once that file is on main.
``--expect 39`` fights the battle on 39 other seeds too, about three minutes each per
processor, so Aurora can tell whether this result was surprising.

Example:
    python -m simulation.runtime.gumas_asymmetric.cli \\
        --canonrec-root ../CanonRec \\
        --scenario simulation/drafts/velar_remnant/SCENARIO__P17_UNION_VS_VELAR_LOYALIST__v0.1__2026-11-28.json \\
        --out /tmp/velar_run
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from typing import Any

from simulation.runtime.gumas_battle_record import asymmetric_battle_record, code_state, head_commit
from simulation.runtime import gumas_run_expectation as expectation
from simulation.runtime.gumas_run_record import dumps, publish

from .other_seeds import battle_expectation
from .paths import output_dir, repo_file, repo_relative
from .run import run_meta, run_to_termination
from .scenario import DOCTRINE_SOURCES, MODE_EVIDENCE, MODE_EXPLORATORY, load_scenario, resolve_asymmetric_inputs


def _record(args: argparse.Namespace, inputs: Any, meta: dict[str, Any], run: dict[str, Any], code: tuple[str, bool]):
    """Build the run record, with a replay command that repeats this run's own choices."""
    scenario = repo_relative(repo_file(args.scenario))
    doctrine = "".join(f" --doctrine {item}" for item in args.doctrine)
    labels = {side: data.get("label", side) for side, data in sorted(inputs.scenario["sides"].items())}
    return asymmetric_battle_record(
        meta, run,
        finished_on=datetime.now(timezone.utc).date().isoformat(),
        title=" against ".join(f"{label} ({side})" for side, label in labels.items()),
        command=f"python -m simulation.runtime.gumas_asymmetric.cli --canonrec-root <CanonRec> "
        f"--scenario {scenario} --mode {args.mode}{doctrine} --out <folder>",
        inputs={
            "scenario": scenario,
            "canonrec_commit": head_commit(args.canonrec_root),
            "seed_u64": str(inputs.run_context["seed_u64"]),
        },
        code=code,
    )


def _run_count(text: str) -> int:
    count = int(text)
    if not expectation.MIN_RUNS <= count <= expectation.MAX_RUNS:
        raise argparse.ArgumentTypeError(f"needs {expectation.MIN_RUNS} to {expectation.MAX_RUNS} other battles")
    return count


def _leave_expectation(args: argparse.Namespace, scenario: Any, doctrine: dict[str, str], record: Any, out: Any):
    """Write what the same battle gave on other seeds, and say how this one compares."""
    expected = battle_expectation(record, (args.canonrec_root, scenario, args.mode, doctrine), args.expect)
    (out / "run_expectation.json").write_text(expectation.dumps(expected), encoding="utf-8")
    if args.publish:
        print(f"expectation for Aurora: {repo_relative(expectation.publish(expected))}")
    print(json.dumps(expectation.compare(record, expected), indent=2))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--canonrec-root", required=True, help="clean CanonRec checkout at the pinned commit")
    parser.add_argument("--scenario", required=True)
    parser.add_argument("--mode", choices=(MODE_EXPLORATORY, MODE_EVIDENCE), default=MODE_EXPLORATORY)
    parser.add_argument(
        "--doctrine",
        action="append",
        default=[],
        metavar="SIDE=SOURCE",
        help=f"override one side's doctrine source ({'|'.join(DOCTRINE_SOURCES)}), e.g. rebel=derived",
    )
    parser.add_argument("--resolve-only", action="store_true", help="resolve inputs and stop before the run")
    parser.add_argument("--out", required=True, help="output directory for run_meta.json and run_record.json")
    parser.add_argument("--publish", action="store_true", help="also put the run record where Aurora looks")
    parser.add_argument(
        "--expect", type=_run_count, metavar="N", help="also fight it on N other seeds, to show what was to be expected"
    )
    args = parser.parse_args(argv)

    overrides = {side: source for side, source in (item.split("=", 1) for item in args.doctrine)}
    scenario = load_scenario(args.scenario)
    inputs = resolve_asymmetric_inputs(args.canonrec_root, scenario, mode=args.mode, doctrine_overrides=overrides)
    out = output_dir(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if args.resolve_only:
        meta = {
            "t0_sha256": inputs.t0["t0_sha256"],
            "run_identity_sha256": inputs.run_context["run_identity_sha256"],
            "evidence_grade": inputs.evidence_grade,
            "non_evidence_reasons": inputs.non_evidence_reasons,
            "doctrine_by_side": inputs.doctrine_by_side,
        }
    else:
        code = code_state()
        run = run_to_termination(inputs)
        meta = run_meta(inputs, run)
        record = _record(args, inputs, meta, run, code)
        (out / "run_record.json").write_text(dumps(record), encoding="utf-8")
        if args.publish:
            print(f"run record for Aurora: {repo_relative(publish(record))}")
        if args.expect:
            _leave_expectation(args, scenario, overrides, record, out)
    (out / "run_meta.json").write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(meta.get("outcome", meta), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
