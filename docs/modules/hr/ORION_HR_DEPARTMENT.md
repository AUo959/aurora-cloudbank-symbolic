# Orion Station Human Resources (`modules/hr/department`)

The L1 department recorded in CanonRec `canon/L1/station/HUMAN_RESOURCES.md`. CanonRec is the authority;
`config/hr/orion_hr_department.json` is a pinned copy for the runtime.

| Person | Leads | Code |
| --- | --- | --- |
| Helena Vu, Director | Workforce, recruitment, strategy sessions, culture | `workforce.py`, `strategy_session.py`, `culture.py` |
| Tomas Erien, Organizational Architect | The map of teams | `org_map.py` |
| Marla Osei, Onboarding & Cultural Immersion Specialist | Bringing people aboard | `onboarding.py` |
| Lior Venn, Interpersonal Systems Mediator | Conflict | `mediation.py` |

HR recommends and Alex Thorne decides. Nothing in this package hires, moves or names anyone.

## Hold a strategy session

The Pilot asked in April 2025 for a live conversation with HR about whom to hire and which departments to grow. This is it:

```bash
python scripts/hr_strategy_session.py --out session.json
```

Type `idea Security | Head of Cybersecurity | we need someone on this`, `ask org_map who is not placed?`, `matrix` or `done`.
The session ends with a Role-Need Matrix for Thorne. Add `--evidence file.json` to bring workload readings and people who were
assessed for a move:

```json
{
  "readings": [{"department": "Engineering", "role": "Compiler Engineer", "source": "shift log 12", "as_of": "2026-12-27",
                "sustained_overtime_hours": 10}],
  "candidates": []
}
```

Staff answer from facts on record. Code can pass `voice=` to `StrategySession` to have a language model reword what they say.
The facts and the matrix never pass through it. All four are also mesh agents, so they can be messaged at
`private:crew:helena_vu`, `private:crew:tomas_erien`, `private:crew:marla_osei` and `private:crew:lior_venn`.

## How a role gets a recommendation

Each reading goes through the governed staffing engine in `simulation/l1_staffing.py`, which sets the thresholds.

| Recommendation | When |
| --- | --- |
| `measure_first` | Nothing about the role was measured |
| `no_change` | Something was measured and no threshold is met |
| `assess_crew_first` | There is a need, and nobody aboard has been assessed for it |
| `reassign`, `promote_acting` | An assessed person who is not overloaded can do it |
| `open_vacancy` | People were assessed and none can |

`unmeasured` lists what nobody has measured. A missing measure is never treated as good news in the text of a row.

## Limits built in

- **No made-up people.** A need produces a vacancy, never a name.
- **No scores on a person.** `culture.py` averages answers that people agreed to share and hides any value with fewer than
  five answers.
- **No watching.** Mediation cases come only from reports. A party never handles their own case, a case closes only when every
  party agrees, and the summary holds counts alone.
- **Evidence for progress.** An onboarding task needs a record of its completion, and a phase ends at 80 percent.

The 80 percent mark, the task lists, the 24-hour escalation and the 0.6 concern line are design choices kept from the
November 2025 "Helios" module. They are not canon.

## Related changes

- `src/agents/crew/vu.py` answers through this package. It used to return fixed morale and retention figures.
- `modules/hr_system` staffing analysis used random workload. It now reports recorded headcount and measured need.
- Lt. Commander Elian Marr has a crew record but was in pre-arrival when last recorded, so the record is not evidence that
  Marr is aboard.
- `HR` also has a consent design in `modules/hr/consent`. Survey consent here is a flag on each answer and is not yet read
  from that store.

Receipt: `simulation/receipts/ORION_L1__RECEIPT__HR_DEPARTMENT__v1.0__2026-12-27.json`.
