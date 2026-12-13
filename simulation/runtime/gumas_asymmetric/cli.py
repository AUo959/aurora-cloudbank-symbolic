"""Run one asymmetric GUMAS battle and write its run_meta.json.

Example:
    python -m simulation.runtime.gumas_asymmetric.cli \\
        --canonrec-root ../CanonRec \\
        --scenario simulation/drafts/velar_remnant/SCENARIO__P17_UNION_VS_VELAR_LOYALIST__v0.1__2026-11-28.json \\
        --out /tmp/velar_run
"""

from __future__ import annotations

import argparse
import json

from .paths import output_dir
from .run import run_meta, run_to_termination
from .scenario import DOCTRINE_SOURCES, MODE_EVIDENCE, MODE_EXPLORATORY, load_scenario, resolve_asymmetric_inputs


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
    parser.add_argument("--out", required=True, help="output directory for run_meta.json")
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
        meta = run_meta(inputs, run_to_termination(inputs))
    (out / "run_meta.json").write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(meta.get("outcome", meta), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
