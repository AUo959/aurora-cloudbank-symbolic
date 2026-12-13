#!/usr/bin/env python3
"""
crisis_escalation.py — L2-enriched crisis alert layer for GUMAS SIM 2.5

Extends the standard numerical alert system in hourly_retrospective.py with
actor-attributed, bias-informed escalation analysis. Reads the simulation
snapshot and L2 leader profiles to produce a second tier of alerts that name
the specific characters, biases, and faction dynamics driving crisis conditions.

Integration: imported by hourly_retrospective.py via soft import.
Can also be run standalone for point-in-time crisis assessment.

Output alert format (extends existing hourly_retrospective format):
    {
        "code":     str,           # alert code
        "severity": str,           # critical | high | medium | watch
        "message":  str,           # human-readable summary
        # extended L2 fields (present when L2 data available):
        "actor":    str,           # leader display name
        "faction":  str,           # faction display name
        "bias":     str,           # dominant_bias value
        "escalation_modifier": float,  # net bias contribution
    }
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


# ─────────────────────────────────────────────────────────────────────────────
# BIAS → ESCALATION MODIFIER TABLE
# Positive = amplifies escalation risk; negative = dampens it.
# Values calibrated against the 8 BiasType variants in models.py.
# ─────────────────────────────────────────────────────────────────────────────
BIAS_ESCALATION_MODIFIERS: dict[str, float] = {
    "zero_sum_thinking":         +0.25,  # no mutual gain; conflict is zero-sum
    "fear_based_decision_making":+0.22,  # preemptive strikes driven by threat anxiety
    "sunk_cost_fallacy":         +0.18,  # prior losses raise commitment, not retreat
    "survivorship_bias":         +0.12,  # underestimates catastrophic downside risk
    "moral_self_licensing":      +0.10,  # prior restraint unlocks aggressive follow-through
    "confirmation_bias":         +0.06,  # selectively processes evidence to justify course
    "hyper_rationalism_bias":    -0.06,  # calculates outcomes; may de-escalate from loss
    "status_quo_bias":           -0.14,  # resists change — including escalatory change
}

BIAS_CRISIS_DESCRIPTIONS: dict[str, str] = {
    "zero_sum_thinking":         "treats all conflict as inherently competitive; no mutual-gain solution seen",
    "fear_based_decision_making":"may preemptively escalate to forestall perceived imminent threat",
    "sunk_cost_fallacy":         "committed prior losses raise psychological cost of de-escalation",
    "survivorship_bias":         "underweights catastrophic outcomes; overconfident in capacity to absorb loss",
    "moral_self_licensing":      "after restraint, perceives earned license for aggressive follow-on action",
    "confirmation_bias":         "selectively filters evidence; slow to revise escalatory assumptions",
    "hyper_rationalism_bias":    "analytically weighs odds; willing to withdraw from a losing position",
    "status_quo_bias":           "strong preference for present state dampens both escalation and de-escalation",
}

# Per-phase escalation pressure multipliers for insurgencies
INSURGENCY_PHASE_PRESSURE: dict[str, float] = {
    "civil_war":   1.0,
    "active":      0.75,
    "latent":      0.40,
    "suppressed":  0.10,
    "resolved":    0.00,
}

# Per-phase escalation pressure for inter-faction conflicts
CONFLICT_PHASE_PRESSURE: dict[str, float] = {
    "war":         1.0,
    "escalation":  0.85,
    "tension":     0.50,
    "ceasefire":   0.25,
    "resolution":  0.15,
    "peace":       0.00,
}

# Alert thresholds
ACTOR_ESCALATION_CRITICAL_THRESHOLD = 0.55
ACTOR_ESCALATION_HIGH_THRESHOLD     = 0.35
ACTOR_ESCALATION_WATCH_THRESHOLD    = 0.18
SYSTEMIC_PRESSURE_CRITICAL          = 0.50
SYSTEMIC_PRESSURE_HIGH              = 0.30


# ─────────────────────────────────────────────────────────────────────────────
# DATA STRUCTURES
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class LeaderCrisisProfile:
    leader_id: str
    name: str
    faction_id: str
    faction_name: str
    dominant_bias: str
    escalation_threshold: float
    risk_tolerance: float
    war_pressure: float
    bias_modifier: float            # from BIAS_ESCALATION_MODIFIERS
    # Net escalation risk: combines bias, inverse of threshold, war pressure
    net_escalation_risk: float = 0.0

    def compute_net_risk(self, phase_pressure: float = 0.5) -> float:
        """
        net_escalation_risk = bias_modifier + (0.5 - escalation_threshold)
                              + risk_tolerance * 0.3
                              + war_pressure * 0.2
                              + phase_pressure * 0.2
        Clamped to [0.0, 1.0].
        """
        base = self.bias_modifier
        threshold_contrib = (0.5 - self.escalation_threshold)  # low threshold → higher risk
        risk_contrib = (self.risk_tolerance - 0.5) * 0.3
        war_contrib = self.war_pressure * 0.2
        phase_contrib = phase_pressure * 0.2
        raw = base + threshold_contrib + risk_contrib + war_contrib + phase_contrib
        self.net_escalation_risk = max(0.0, min(1.0, raw))
        return self.net_escalation_risk


@dataclass
class FactionCrisisAssessment:
    faction_id: str
    faction_name: str
    leader: LeaderCrisisProfile | None
    active_insurgency_phases: list[str] = field(default_factory=list)
    active_conflict_ids: list[str] = field(default_factory=list)
    insurgency_pressure: float = 0.0
    conflict_pressure: float = 0.0
    combined_pressure: float = 0.0


@dataclass
class SystemCrisisProfile:
    turn: int
    stability_index: float
    risk_index: float
    leader_profiles: list[LeaderCrisisProfile] = field(default_factory=list)
    faction_assessments: list[FactionCrisisAssessment] = field(default_factory=list)
    systemic_escalation_pressure: float = 0.0
    # Top offenders (highest net_escalation_risk)
    top_escalation_actors: list[LeaderCrisisProfile] = field(default_factory=list)


# ─────────────────────────────────────────────────────────────────────────────
# CORE LOGIC
# ─────────────────────────────────────────────────────────────────────────────

def _load_snapshot(snapshot_path: Path) -> dict[str, Any]:
    with open(snapshot_path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _build_leader_profiles(
    leaders: dict[str, dict],
    factions: dict[str, dict],
) -> dict[str, LeaderCrisisProfile]:
    profiles: dict[str, LeaderCrisisProfile] = {}
    for lid, l in leaders.items():
        faction_id = l.get("faction_id", "")
        faction = factions.get(faction_id, {})
        bias = l.get("dominant_bias", "")
        modifier = BIAS_ESCALATION_MODIFIERS.get(bias, 0.0)
        profile = LeaderCrisisProfile(
            leader_id=lid,
            name=l.get("name", lid),
            faction_id=faction_id,
            faction_name=faction.get("name", faction_id),
            dominant_bias=bias,
            escalation_threshold=float(l.get("escalation_threshold", 0.5)),
            risk_tolerance=float(l.get("risk_tolerance", 0.5)),
            war_pressure=float(l.get("war_pressure", 0.0)),
            bias_modifier=modifier,
        )
        profiles[lid] = profile
    return profiles


def _build_faction_assessments(
    factions: dict[str, dict],
    leader_profiles: dict[str, LeaderCrisisProfile],
    conflicts: dict[str, dict] | list,
    insurgencies: list[dict],
) -> dict[str, FactionCrisisAssessment]:
    assessments: dict[str, FactionCrisisAssessment] = {}

    for fid, f in factions.items():
        leader_id = f.get("leader_id")
        leader = leader_profiles.get(leader_id) if leader_id else None
        assessments[fid] = FactionCrisisAssessment(
            faction_id=fid,
            faction_name=f.get("name", fid),
            leader=leader,
        )

    # Map insurgencies to host factions
    for ins in insurgencies:
        host = ins.get("host_faction_id", "")
        phase = ins.get("phase", "latent")
        if host in assessments:
            assessments[host].active_insurgency_phases.append(phase)
            pressure = INSURGENCY_PHASE_PRESSURE.get(phase, 0.0)
            # Scale by insurgent_strength
            strength = float(ins.get("insurgent_strength", 0.5))
            assessments[host].insurgency_pressure = max(
                assessments[host].insurgency_pressure,
                pressure * strength,
            )

    # Map conflicts to party factions
    conflict_list = conflicts if isinstance(conflicts, list) else conflicts.values()
    for conflict in conflict_list:
        cid = conflict.get("conflict_id", "?")
        phase = conflict.get("phase", "tension")
        phase_pressure = CONFLICT_PHASE_PRESSURE.get(phase, 0.25)
        for party in conflict.get("parties", []):
            if party in assessments:
                assessments[party].active_conflict_ids.append(cid)
                assessments[party].conflict_pressure = max(
                    assessments[party].conflict_pressure,
                    phase_pressure,
                )

    # Compute combined pressure and leader net risk
    for fid, a in assessments.items():
        combined = max(a.insurgency_pressure, a.conflict_pressure)
        a.combined_pressure = combined
        if a.leader:
            a.leader.compute_net_risk(phase_pressure=combined)

    return assessments


def build_system_crisis_profile(snapshot_path: Path) -> SystemCrisisProfile:
    """Parse snapshot and compute the full system crisis profile."""
    snap = _load_snapshot(snapshot_path)
    base = snap.get("base_state", {})
    metrics = snap.get("latest_metrics", {})
    v3 = snap.get("v3_state", {})

    turn = int(snap.get("turn", 0))
    stability = float(metrics.get("stability_index", 0.5))
    risk = float(metrics.get("risk_index", 0.5))

    leaders_raw = base.get("leaders", {})
    factions_raw = base.get("factions", {})
    conflicts_raw = base.get("conflicts", {})
    insurgencies_raw = v3.get("insurgencies", [])

    leader_profiles = _build_leader_profiles(leaders_raw, factions_raw)
    faction_assessments = _build_faction_assessments(
        factions_raw, leader_profiles, conflicts_raw, insurgencies_raw
    )

    # Systemic escalation pressure: mean of all leaders' net_escalation_risk
    # weighted by their faction's military_strength
    weighted_sum = 0.0
    weight_total = 0.0
    for lid, lp in leader_profiles.items():
        mil = float(factions_raw.get(lp.faction_id, {}).get("military_strength", 0.5))
        weighted_sum += lp.net_escalation_risk * max(0.1, mil)
        weight_total += max(0.1, mil)
    systemic = weighted_sum / weight_total if weight_total > 0 else 0.0

    # Top 5 escalation actors
    top = sorted(leader_profiles.values(), key=lambda x: x.net_escalation_risk, reverse=True)[:5]

    return SystemCrisisProfile(
        turn=turn,
        stability_index=stability,
        risk_index=risk,
        leader_profiles=list(leader_profiles.values()),
        faction_assessments=list(faction_assessments.values()),
        systemic_escalation_pressure=systemic,
        top_escalation_actors=top,
    )


# ─────────────────────────────────────────────────────────────────────────────
# ALERT GENERATION
# ─────────────────────────────────────────────────────────────────────────────

def build_l2_enriched_alerts(snapshot_path: Path) -> list[dict[str, Any]]:
    """
    Main entry point for hourly_retrospective.py integration.
    Returns a list of alert dicts in the standard format, extended with L2 fields.
    """
    try:
        profile = build_system_crisis_profile(snapshot_path)
    except Exception as exc:
        # Graceful degradation — do not interrupt retrospective on L2 failure
        return [
            {
                "code": "L2_CRISIS_MODULE_ERROR",
                "severity": "watch",
                "message": f"L2 crisis enrichment unavailable: {exc}",
            }
        ]

    alerts: list[dict[str, Any]] = []

    # ── 1. Per-actor escalation alerts ─────────────────────────────────────
    for lp in profile.leader_profiles:
        risk = lp.net_escalation_risk
        if risk < ACTOR_ESCALATION_WATCH_THRESHOLD:
            continue

        bias_desc = BIAS_CRISIS_DESCRIPTIONS.get(lp.dominant_bias, lp.dominant_bias)

        if risk >= ACTOR_ESCALATION_CRITICAL_THRESHOLD:
            severity = "critical"
            code = f"L2_ACTOR_CRITICAL__{lp.leader_id.upper()}"
        elif risk >= ACTOR_ESCALATION_HIGH_THRESHOLD:
            severity = "high"
            code = f"L2_ACTOR_HIGH__{lp.leader_id.upper()}"
        else:
            severity = "watch"
            code = f"L2_ACTOR_WATCH__{lp.leader_id.upper()}"

        message = (
            f"{lp.name} ({lp.faction_name}) — escalation risk {risk:.3f}. "
            f"Bias: {lp.dominant_bias} ({bias_desc}). "
            f"esc_threshold={lp.escalation_threshold:.3f}, "
            f"risk_tolerance={lp.risk_tolerance:.3f}."
        )
        alerts.append(
            {
                "code": code,
                "severity": severity,
                "message": message,
                "actor": lp.name,
                "faction": lp.faction_name,
                "bias": lp.dominant_bias,
                "escalation_modifier": round(lp.net_escalation_risk, 4),
            }
        )

    # ── 2. Civil war actor alerts ───────────────────────────────────────────
    snap = _load_snapshot(snapshot_path)
    v3 = snap.get("v3_state", {})
    factions_raw = snap.get("base_state", {}).get("factions", {})
    insurgencies = v3.get("insurgencies", [])

    civil_war_factions: set[str] = {
        ins["host_faction_id"]
        for ins in insurgencies
        if ins.get("phase") == "civil_war"
    }

    for fid in civil_war_factions:
        f = factions_raw.get(fid, {})
        lid = f.get("leader_id")
        lp = next((x for x in profile.leader_profiles if x.leader_id == lid), None)
        if lp is None:
            continue
        bias_desc = BIAS_CRISIS_DESCRIPTIONS.get(lp.dominant_bias, lp.dominant_bias)
        ins_count = sum(1 for ins in insurgencies
                        if ins.get("host_faction_id") == fid and ins.get("phase") == "civil_war")
        message = (
            f"{lp.name} ({lp.faction_name}) is governing a faction in civil war "
            f"({ins_count} active civil war insurgenc{'y' if ins_count == 1 else 'ies'}). "
            f"Leader bias {lp.dominant_bias}: {bias_desc}. "
            f"Net escalation risk: {lp.net_escalation_risk:.3f}."
        )
        alerts.append(
            {
                "code": f"L2_CIVIL_WAR_ACTOR__{fid.upper()}",
                "severity": "high",
                "message": message,
                "actor": lp.name,
                "faction": lp.faction_name,
                "bias": lp.dominant_bias,
                "escalation_modifier": round(lp.net_escalation_risk, 4),
            }
        )

    # ── 3. Bias amplifier in active conflict ────────────────────────────────
    base = snap.get("base_state", {})
    conflicts_raw = base.get("conflicts", {})
    conflict_list = (
        conflicts_raw.values()
        if isinstance(conflicts_raw, dict)
        else conflicts_raw
    )

    HIGH_RISK_BIASES = {"zero_sum_thinking", "fear_based_decision_making", "sunk_cost_fallacy"}

    for conflict in conflict_list:
        cid = conflict.get("conflict_id", "?")
        phase = conflict.get("phase", "")
        if phase in ("peace", "resolved"):
            continue
        parties = conflict.get("parties", [])
        amplifiers = []
        for party in parties:
            lid = factions_raw.get(party, {}).get("leader_id")
            lp = next((x for x in profile.leader_profiles if x.leader_id == lid), None)
            if lp and lp.dominant_bias in HIGH_RISK_BIASES:
                amplifiers.append(lp)
        if len(amplifiers) >= 2:
            names = " vs ".join(
                f"{lp.name} ({lp.dominant_bias})" for lp in amplifiers
            )
            message = (
                f"Conflict {cid} (phase: {phase}) has {len(amplifiers)} high-risk bias actors "
                f"among its parties: {names}. "
                f"Combined bias escalation modifier: "
                f"{sum(lp.bias_modifier for lp in amplifiers):+.2f}."
            )
            alerts.append(
                {
                    "code": f"L2_BIAS_AMPLIFIER__{cid.upper()}",
                    "severity": "medium",
                    "message": message,
                    "escalation_modifier": round(
                        sum(lp.bias_modifier for lp in amplifiers), 4
                    ),
                }
            )
        elif len(amplifiers) == 1:
            lp = amplifiers[0]
            message = (
                f"Conflict {cid} (phase: {phase}): {lp.name} ({lp.faction_name}) "
                f"holds {lp.dominant_bias} — "
                f"{BIAS_CRISIS_DESCRIPTIONS.get(lp.dominant_bias, '')} "
                f"(modifier: {lp.bias_modifier:+.2f})."
            )
            alerts.append(
                {
                    "code": f"L2_BIAS_WATCH__{cid.upper()}__{lp.faction_id.upper()}",
                    "severity": "watch",
                    "message": message,
                    "actor": lp.name,
                    "faction": lp.faction_name,
                    "bias": lp.dominant_bias,
                    "escalation_modifier": round(lp.bias_modifier, 4),
                }
            )

    # ── 4. Systemic escalation pressure ────────────────────────────────────
    sep = profile.systemic_escalation_pressure
    if sep >= SYSTEMIC_PRESSURE_CRITICAL:
        top_names = ", ".join(
            f"{lp.name} ({lp.dominant_bias}, {lp.net_escalation_risk:.2f})"
            for lp in profile.top_escalation_actors[:3]
        )
        alerts.append(
            {
                "code": "L2_SYSTEMIC_ESCALATION_CRITICAL",
                "severity": "critical",
                "message": (
                    f"Systemic bias-weighted escalation pressure {sep:.3f} exceeds "
                    f"critical threshold {SYSTEMIC_PRESSURE_CRITICAL:.3f}. "
                    f"Top actors: {top_names}."
                ),
                "escalation_modifier": round(sep, 4),
            }
        )
    elif sep >= SYSTEMIC_PRESSURE_HIGH:
        top_names = ", ".join(
            f"{lp.name} ({lp.dominant_bias})"
            for lp in profile.top_escalation_actors[:3]
        )
        alerts.append(
            {
                "code": "L2_SYSTEMIC_ESCALATION_HIGH",
                "severity": "high",
                "message": (
                    f"Systemic bias-weighted escalation pressure {sep:.3f} above "
                    f"high threshold {SYSTEMIC_PRESSURE_HIGH:.3f}. "
                    f"Key actors: {top_names}."
                ),
                "escalation_modifier": round(sep, 4),
            }
        )

    # ── 5. Low-stability + high-aggression leader (precondition flag) ──────
    if profile.stability_index < 0.40:
        precondition_actors = [
            lp for lp in profile.leader_profiles
            if lp.dominant_bias in HIGH_RISK_BIASES and lp.net_escalation_risk > 0.20
        ]
        if precondition_actors:
            names = ", ".join(
                f"{lp.name} ({lp.faction_name}, {lp.dominant_bias})"
                for lp in precondition_actors[:4]
            )
            alerts.append(
                {
                    "code": "L2_ESCALATION_PRECONDITION",
                    "severity": "high",
                    "message": (
                        f"Stability {profile.stability_index:.3f} below 0.40 while "
                        f"{len(precondition_actors)} high-aggression-bias leader(s) hold power: "
                        f"{names}. Pre-crisis escalation window open."
                    ),
                    "escalation_modifier": round(
                        max(lp.net_escalation_risk for lp in precondition_actors), 4
                    ),
                }
            )

    return alerts


# ─────────────────────────────────────────────────────────────────────────────
# STANDALONE ENTRY POINT
# ─────────────────────────────────────────────────────────────────────────────

def _print_crisis_report(profile: SystemCrisisProfile) -> None:
    print(f"\n{'='*72}")
    print(f"  L2 CRISIS ASSESSMENT  —  Turn {profile.turn}")
    print(f"  stability={profile.stability_index:.4f}  risk={profile.risk_index:.4f}")
    print(f"  systemic_escalation_pressure={profile.systemic_escalation_pressure:.4f}")
    print(f"{'='*72}")

    print("\n[ TOP ESCALATION ACTORS ]")
    for lp in profile.top_escalation_actors:
        bar = "█" * max(1, int(lp.net_escalation_risk * 20))
        bias_mod_str = f"{lp.bias_modifier:+.2f}"
        print(
            f"  {lp.name:<40} {bar:<20} {lp.net_escalation_risk:.3f}"
            f"  bias={lp.dominant_bias} ({bias_mod_str})"
            f"  faction={lp.faction_name}"
        )

    print("\n[ FACTION CRISIS STATUS ]")
    for fa in sorted(
        profile.faction_assessments,
        key=lambda x: x.combined_pressure,
        reverse=True,
    )[:8]:
        leader_str = (
            f"{fa.leader.name} ({fa.leader.dominant_bias})"
            if fa.leader
            else "no leader"
        )
        print(
            f"  {fa.faction_name:<35} combined_pressure={fa.combined_pressure:.3f}"
            f"  ins={fa.insurgency_pressure:.3f}  conf={fa.conflict_pressure:.3f}"
            f"  leader={leader_str}"
        )


def _write_json_summary(profile: SystemCrisisProfile, output_path: Path) -> None:
    summary = {
        "turn": profile.turn,
        "stability_index": profile.stability_index,
        "risk_index": profile.risk_index,
        "systemic_escalation_pressure": profile.systemic_escalation_pressure,
        "top_escalation_actors": [
            {
                "leader_id": lp.leader_id,
                "name": lp.name,
                "faction_id": lp.faction_id,
                "faction_name": lp.faction_name,
                "dominant_bias": lp.dominant_bias,
                "bias_modifier": lp.bias_modifier,
                "escalation_threshold": lp.escalation_threshold,
                "risk_tolerance": lp.risk_tolerance,
                "war_pressure": lp.war_pressure,
                "net_escalation_risk": lp.net_escalation_risk,
            }
            for lp in profile.top_escalation_actors
        ],
        "faction_assessments": [
            {
                "faction_id": fa.faction_id,
                "faction_name": fa.faction_name,
                "leader_id": fa.leader.leader_id if fa.leader else None,
                "leader_name": fa.leader.name if fa.leader else None,
                "dominant_bias": fa.leader.dominant_bias if fa.leader else None,
                "insurgency_pressure": fa.insurgency_pressure,
                "conflict_pressure": fa.conflict_pressure,
                "combined_pressure": fa.combined_pressure,
                "active_insurgency_phases": fa.active_insurgency_phases,
                "active_conflict_ids": fa.active_conflict_ids,
            }
            for fa in profile.faction_assessments
        ],
    }
    with open(output_path, "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)
    print(f"\n[crisis_escalation] JSON summary → {output_path}")


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(
        description="Standalone L2 crisis escalation assessment for GUMAS SIM 2.5"
    )
    parser.add_argument(
        "--snapshot",
        default=str(Path(__file__).parent / "advanced_skill_output.json"),
        help="Path to advanced_skill_output.json (default: sibling file)",
    )
    parser.add_argument(
        "--json-out",
        default=str(Path(__file__).parent / "L2_CRISIS_ASSESSMENT_latest.json"),
        help="Where to write the JSON summary",
    )
    parser.add_argument(
        "--alerts-only",
        action="store_true",
        help="Print only the generated alert dicts as JSON",
    )
    args = parser.parse_args()

    snapshot_path = Path(args.snapshot).resolve()
    if not snapshot_path.exists():
        print(f"ERROR: snapshot not found at {snapshot_path}", file=sys.stderr)
        sys.exit(1)

    profile = build_system_crisis_profile(snapshot_path)
    alerts = build_l2_enriched_alerts(snapshot_path)

    if args.alerts_only:
        print(json.dumps(alerts, indent=2))
        return

    _print_crisis_report(profile)
    _write_json_summary(profile, Path(args.json_out).resolve())

    print(f"\n[ L2-ENRICHED ALERTS ({len(alerts)} total) ]")
    for a in alerts:
        marker = {"critical": "🔴", "high": "🟠", "medium": "🟡", "watch": "🔵"}.get(
            a["severity"], "⚪"
        )
        print(f"  {marker} [{a['severity'].upper():8}] {a['code']}")
        print(f"           {a['message']}")
        print()


if __name__ == "__main__":
    main()
