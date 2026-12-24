# Orion builder simulation

A deterministic L1 simulation of the institution that designed, launched and assembled Orion Station. It hires, designs,
fabricates, launches, assembles and verifies month by month until the station is commissioned. The body that operates the
finished station is simulated in [ORION_OPERATOR_SIMULATION.md](ORION_OPERATOR_SIMULATION.md).

Results are run state. The name derived below becomes canon only through a CanonRec commit.

| Piece | Path |
| --- | --- |
| Evidence, benchmarks, assumptions and unknowns | `config/l1_builder_model.json` |
| Scenario inputs | `simulation/l1_builder_model.py` |
| Engine | `simulation/l1_builder.py` |
| Kind of body and name | `simulation/l1_builder_charter.py`, `simulation/l1_builder_name_screen.py` |
| Source tests | `simulation/l1_builder_adjudication.py` |
| Recorded results | `simulation/receipts/ORION_L1__RECEIPT__BUILDER_INSTITUTION__v1.0__2026-12-24.json` |
| Recorded name screen | `simulation/receipts/ORION_L1__RECEIPT__BUILDER_NAME_SCREEN__v1.0__2026-12-24.json` |
| Tests | `tests/test_l1_builder_simulation.py` |

Reproduce the build results in about a second:

```bash
python simulation/l1_builder_adjudication.py --output receipt.json
```

## How a month runs

1. The institution hires toward its workload, no faster than its growth limit.
2. Designers work ahead of the factories. Nothing is fabricated before it is designed.
3. Full loads launch, with the builders' food and water first. A lost load is built again.
4. The yard installs the next assembly once everything it depends on has been verified.
5. Each assembly faces a verification gate. A failed gate is repeated.
6. After the last gate comes two years of commissioning.

The assemblies and their order of dependence come from CanonRec's construction build graph: core, docking, rotating joint,
ring, power and thermal, and life support. An assembly yard goes up before any of them.

## How large an institution

The station's 84,000 t is sourced. How much labor each tonne takes is not, so the study sweeps from an aircraft carrier's
482 hours a tonne to 100 times that. Launch mass, delivered share and yard productivity are Codex's proposed planning
values. Each case ran on three seeds.

| Launches a year | Years to full mass | Peak ground staff at 1, 10 and 100 times carrier labor |
| ---: | ---: | --- |
| 60 | 69 to 78 | 1,700 / 17,000 / 173,000 |
| 120 | 34 to 44 | 2,200 / 22,000 / 222,000 |
| 240 | 19 to 30 | 3,200 / 32,000 / 319,000 |
| 480 | 16 to 25 | 3,600 / 36,000 / 358,000 |

- **Every case needs about 3,200 to 3,800 launches.** The International Space Station took 42 assembly flights.
- **The assembly crew sets the floor.** With 400 builders in orbit, launching faster than about 480 times a year gains
  little. With 3,200 builders and up to 1,920 launches a year the mass still takes about 12 years.
- **Peak size is bounded, not known.** The highest case, 358,000 people, is close to Apollo's peak of 400,000.
- **It shrinks once the station is finished.** Codex's upkeep proposal needs about 18 launches a year.

## Which build history fits

The Archimedes record puts people aboard while the station was still growing: a habitat expansion on 29 October 2024, a
hull breach with no casualties on 5 December and a doubling of solar power on 18 February 2025. The full-mass readout is
dated 18 November 2025.

| Order of work | People aboard before the recorded expansion? | Verdict |
| --- | --- | --- |
| Make the core livable, then add the ring | Yes, for every mass split tested | Fits |
| Close the ring, then add power and life support | No, for every mass split tested | Ruled out |

So the station was occupied while it was being built. With 400 builders, at least 89% of its mass already stood at the
recorded expansion. If the readout's date and mass are both literal, the institution was founded about 16 years or more before
November 2025 with 400 builders, and about 12 years before it with 3,200. Codex's studies count forward from 2026
instead. The two calendars are not reconciled, so this simulation gives durations and no founding year.

One opening food store lasts the founding crew of four for 1,755 days. The Earth-side operator could therefore begin as a
small part of the builder and grow as the crew did.

## What kind of body, and its name

**First half.** Five shuttle records and a probe record name what they belong to. All six open with "Orion Research", as
in "Orion Research Fleet". The root is read from those records, not chosen.

**Second half.** Twenty kinds of body were judged by the same rules:

| Evidence | Rules out |
| --- | --- |
| It built a station, bought equipment under warranty and flies a fleet | Treaties, councils, leagues, foundations |
| Its work continues after construction | Program, Project |
| Mission control proposes and the station disposes | Authority, Command |

Whether one sponsor could have carried the work was simulated. Sponsors leave at 1% to 10% a year and take one to four
years to replace, over the shortest, reference and longest builds. One sponsor finishes the station 52% of the time on
average and reaches 90% in only one of 12 cases. Two to eight sponsors reach 90% in the others. That counts against
Agency and Corporation without excluding them.

Consortium is the only remaining word that itself means several bodies pooling resources. Institute and Organization still
fit but say nothing about sponsors. All five surviving names were screened with NameService against 245 reserved names and
the full text of canon. None collides. The derived name is **Orion Research Consortium**.

"Fleet Command", which the Station Commander reports to, then reads naturally as the command of the Orion Research Fleet.
The Constancy record calls that ship the Fleet Command vessel. This is an inference and no source states it.

## Limits

- "Orion Research" is better supported than "Consortium". The meanings given to the 20 words are declared in the model
  file, and the funding result depends on assumed replacement times and an assumed 50% funding floor.
- The parent body could have used a different name from its fleet. No source shows one.
- Members, founders, officers, headquarters, site and founding year stay `UNKNOWN`. Nothing in the simulation tells
  candidates apart, so it does not supply them.
- Only Earth supply is modeled. Codex's lunar supply option would cut Earth launches.
- The split of mass between assemblies is unknown. Three splits were tried, and the livable-core result holds in each.
- Hiring speed, launch losses, gate failures, yard mass and staff overheads are assumptions listed in the model file.
- Money is not modeled.

## Sources outside the project

- [GAO-17-575](https://www.gao.gov/assets/gao-17-575.pdf), Table 5: 49.0 million labor hours for CVN 78 (estimated)
- [GlobalSecurity](https://www.globalsecurity.org/military/systems/ship/cvn-78-specs.htm): about 100,000 long tons
- [The Planetary Society](https://www.planetary.org/space-missions/apollo): 400,000 people at Apollo's peak
- [NASA](https://www.nasa.gov/international-space-station/space-station-facts-and-figures/): 42 assembly flights
