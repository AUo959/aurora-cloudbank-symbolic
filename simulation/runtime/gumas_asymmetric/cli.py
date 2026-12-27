"""Run one asymmetric GUMAS battle and write its run_meta.json and run_record.json.

The run record is the short account Aurora reads. ``--publish`` also puts it in
``simulation/runs/gumas/records/``; it reaches Aurora once that file is on main.

Example:
    python -m simulation.runtime.gumas_asymmetric.cli \\
        --canonrec-root ../CanonRec \\
        --scenario simulation/drafts/velar_remnant/SCENARIO__P17_UNION_VS_VELAR_LOYALIST__v0.1__2026-11-28.json \\
        --out /tmp/velar_run
"""

from __future__ import annotations

import argparse
import json
import subprocess  # nosec B404 - fixed git command, no shell
from datetime import datetime, timezone
from typing import Any

from simulation.runtime.gumas_battle_record import asymmetric_battle_record, code_state
from simulation.runtime.gumas_run_record import dumps, publish

from .paths import output_dir, repo_file, repo_relative
from .run import run_meta, run_to_termination
from .scenario import DOCTRINE_SOURCES, MODE_EVIDENCE, MODE_EXPLORATORY, load_scenario, resolve_asymmetric_inputs


def _canonrec_commit(root: str) -> str:
    command = ["git", "-C", root, "rev-parse", "HEAD"]
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout.strip()  # nosec B603 B607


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
            "canonrec_commit": _canonrec_commit(args.canonrec_root),
            "seed_u64": str(inputs.run_context["seed_u64"]),
        },
        code=code,
    )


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
    args = parser.parse_args(argv)

    overrides = {side: source for side, source in (item.split("=", 1) for item in args.doctrine)}
    inputs = resolve_asymmetric_inputs(
        args.canonrec_root, load_scenario(args.scenario), mode=args.mode, doctrine_overrides=overrides
    )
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
    (out / "run_meta.json").write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(meta.get("outcome", meta), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
