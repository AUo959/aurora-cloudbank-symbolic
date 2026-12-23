# Orion operator simulation

A deterministic L1 simulation of the Earth-side institution that operates Orion Station. The operator recruits people,
launches supplies and proposes growth. The station decides what to accept.

Everything it produces is run state. It names nobody, asserts no organization name and promotes nothing to canon.

| Piece | Path |
| --- | --- |
| Evidence, assumptions and unknowns | `config/l1_operator_model.json` |
| Scenario inputs | `simulation/l1_operator_model.py` |
| Engine | `simulation/l1_operator.py` |
| Source tests | `simulation/l1_operator_adjudication.py` |
| Recorded results | `simulation/receipts/ORION_L1__RECEIPT__OPERATOR_SIMULATION__v1.0__2026-12-23.json` |
| Tests | `tests/test_l1_operator_simulation.py` |

Reproduce the results in under a minute on four cores:

```bash
python simulation/l1_operator_adjudication.py --output receipt.json
```

## Why an operator exists

| Source (CanonRec) | What it establishes |
| --- | --- |
| Staff registry, line 24 | The Station Commander reports to "Fleet Command", which no source defines |
| Ground Segment doctrine, section 2 (CANON) | Earth-side mission control proposes and the station disposes |
| Life infrastructure, lines 183-186 | Major resupply launches from Earth about every 180 days |
| Life infrastructure, line 249 | People take leave on Earth and return |

The operator's name, legal form, owners, headquarters, headcount, budget, officers and founding date are `UNKNOWN`.
So is its relationship to Fleet Command. It is not GUMAS (L2), QGIA (a peer), an equipment supplier or the Pilot. The
Pilot is a communications position at the operator's boundary and is never simulated.

## How a day runs

1. Shipments arrive. A relief takes over a seat, or a new arrival fills an empty one.
2. People who must leave early go, and the station asks for replacements.
3. The station asks for reliefs ahead of each tour end.
4. On each review day the operator approves the oldest requests and may propose growth.
5. The station accepts growth only if a full food store outlasts the longest planned gap between deliveries.
6. Launches fly, or are cancelled with everyone still ashore.
7. The station eats.

Personnel changes go through the governed staffing ledger in `simulation/l1_staffing.py`, so new arrivals stay minimal
records with no invented name or biography. The receipts attached to them are simulated consent, not real approval.

## What the first run settles

The station sources give a 90-day food reserve, launches every 180 days, "87% self-sufficient" and "emergency reserves
maintained for 180 days". Each reading ran on five seeds and four launch phases over 1,080 days.

| Reading | Food holds? | Verdict |
| --- | --- | --- |
| Only the major launches carry food | No. At least one run goes short for 467 days or more at every phase | Ruled out |
| 87% self-sufficiency includes food | Yes | Ruled out by source: hydroponics yields 12 kg a week, 1.2% of food eaten |
| A separate 180-day food reserve exists | Only until one major launch is cancelled | Conflicts with the 90-day figure |
| A second food line flies between majors | Yes, if it flies often enough | Best supported |

How often the second line must fly:

| Interval | All launches fly | One second-line launch lost |
| ---: | --- | --- |
| 30 days | Holds | Holds |
| 45 days | Holds | Fails at some launch phases |
| 60 days | Holds | Fails at some launch phases |
| 75 days or more | Fails | Fails |

So the operator must deliver food at least every 60 days, and about monthly to absorb any single lost launch. The 87%
and 180-day figures must describe something other than food. The sources leave room for this: they call the 180-day
launches "major", and they mention separate supply runs. They do not state a second line's cadence or origin.

Two organizational results depend on declared assumptions:

- **Rotation.** With 78 people on 720-day tours and launches every 180 days, 12 seats per launch leaves 32% of
  person-days served past the planned tour. With 24 seats it is 1.5%.
- **Growth.** The station refuses to grow from 78 people with a second line every 60 days. With one every 30 days it
  reaches 112 people on day 1,127. Hiring in waves is slow because each wave waits for a launch: replaying the
  recovered 2025 hiring-wave sizes takes 1,312 days from 4 to 42 people, against 407 in a single wave. Those waves are
  project records, so this is a scenario and not a founding date.

## Limits

- Tour length, seats, food mass, recruiting speed and early departures are assumptions with no station source. Each is
  listed with its reason in the model file.
- The second line uses the same 45 to 70 day transit as the majors. A nearer supplier would relax the 60-day limit.
- The food store stays sized for 78 people when the complement changes.
- How people travel to Orion is unknown. The model puts them on the major launches.
- Money is not modeled, because no source gives a budget or a funder.
- The engine is not connected to `OrionL1Runtime`. It shares the staffing ledger format only.
