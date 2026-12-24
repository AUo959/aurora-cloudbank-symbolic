# Orion builder simulation

A deterministic L1 simulation of the institution that designed, launched and assembled Orion Station. It hires, designs,
fabricates, launches, assembles and verifies month by month until the station is commissioned. The body that operates the
finished station is simulated in [ORION_OPERATOR_SIMULATION.md](ORION_OPERATOR_SIMULATION.md).

Results are run state, not canon. The simulation does not derive the institution's name. An old chat export does give one,
and [it is tested below](#a-recovered-founding-story).

| Piece | Path |
| --- | --- |
| Evidence, benchmarks, assumptions and unknowns | `config/l1_builder_model.json` |
| Scenario inputs | `simulation/l1_builder_model.py` |
| Engine | `simulation/l1_builder.py` |
| Sponsors | `simulation/l1_builder_charter.py` |
| Founding and naming | `simulation/l1_builder_founding.py` |
| Descent from Project Reflex | `simulation/l1_builder_lineage.py` |
| Reading the station's dates | `simulation/l1_builder_calendar.py` |
| Recovered founding story | `config/l1_builder_history.json`, `simulation/l1_builder_history.py` |
| Real foundings it draws on | `config/l1_founding_cases.json` |
| Source tests | `simulation/l1_builder_adjudication.py` |
| Recorded results | `simulation/receipts/ORION_L1__RECEIPT__BUILDER_INSTITUTION__v1.0__2026-12-24.json` |
| Tests | `tests/test_l1_builder_simulation.py`, `tests/test_l1_builder_lineage.py`, `tests/test_l1_builder_history.py`, `tests/test_l1_builder_calendar.py`, `tests/test_l1_prototype_secrecy.py` |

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

## One sponsor or several

Sponsors leave at 1% to 10% a year and take one to four years to replace, over the shortest, reference and longest
builds. One sponsor finishes the station 52% of the time on average and reaches 90% in only one of 12 cases. Two to eight
sponsors reach 90% in the others. Several sponsors is therefore the likelier history, not a certain one.

## What its founding would have named it

An earlier version of this study read "Orion Research" off the vessel records and picked a word that fitted. That was a
deduction from labels made after the ships existed, so it could not show what the founders called themselves. This one
simulates the founding.

1. Two to eight sponsors each send a delegate. There is no station yet.
2. Each delegate thinks they are founding either one station or a body with wider work. Canon does not say which, so the
   share is swept from none to all.
3. Each proposes a name the way a real body with that purpose was named. The study uses 21 real foundings, 14 for one
   facility and 7 for wider work.
4. Delegates take up one another's proposals until all agree.
5. The body lives through the build and may be renamed, at the rate the real bodies were (about 0.9% a year).

| Delegates founding one station | Body takes the station's name | Commonest single outcome |
| ---: | ---: | ---: |
| None | 0% | 27% to 30% |
| Half | 41% to 43% | 16% to 20% |
| All | 86% | 24% to 33% |

**No name is derived.** A name would count at 90% of foundings, and no case comes near it. The word for the kind of body is
the least certain part: "Consortium" never passes 12%, and the word changes during the build in 10% to 44% of runs.

**The method was checked on the real cases.** Predicting each from the others gets 19 of 21 right on whether the body took
its facility's name, and only 5 of 21 right on the word for the kind of body.
The first score is flattering, because the cases were sorted by purpose with their names already known.

### What this says about the evidence

- **"Orion Research Fleet" does not name the parent.** It can be read as the research fleet of Orion Station. The craft
  are also designated Orion Research Shuttle and Orion Research Probe, where "Research" describes the craft.
- **English is not evidence either.** Station records are in English, but no source gives the founders' languages. CERN's
  initials come from a French name. When NASA sought a station name in 1988, it asked for one that would translate into
  its partners' languages. A proper name such as "Orion" can cross languages. A word such as "Consortium" gets translated.
- **One fact would decide most of it:** whether the institution was founded for Orion alone or for wider work that came to
  include it. Whether the station was already called Orion at the founding matters as well.
- **Project Reflex is a lead toward wider work.** It is tested in the next section.

## Whether Orion grew out of Project Reflex

The v2.6 station dossier says Orion "descends directly from Project Reflex (2038)", an ethics arbiter whose design
"evolved from proof-of-concept core to self-sustaining moral habitat". It names no organization.

**Taken as written, the dates conflict.** [A later section](#one-station-two-ways-of-dating-it) reconciles them. Two
groups of records keep different clocks:

| Clock | Project Reflex | Station described | Years between | Room for a 16 to 78 year build? |
| --- | ---: | ---: | ---: | --- |
| The dossier's own date, Earth Synclock 2147.312 | 2038 | 2147 | 109 | Yes, with 31 to 93 years spare |
| Fleet records and the technical readout | 2038 | 2025 | -13 | No |

The dossier agrees with itself. The lineage fails only when its 2038 is set beside the 2023 to 2025 dates of the fleet
records and the readout. Reading 2147 as a calendar year is an inference, and nothing here shows which clock is right. The
clocks are not merged, and no date is changed.

Three histories were run on the dossier's clock, 3,000 runs each:

| History | Named after Orion | Named after Reflex | Neither |
| --- | ---: | ---: | ---: |
| Founded for Reflex, then builds Orion | 3% to 11% | 76% to 84% | 13% to 14% |
| A new body founded for Orion | 86% to 88% | 0% | 12% to 14% |
| A body founded for the whole nine-node chain | 3% to 11% | 0% | 89% to 97% |

- **No history settles a name.** The commonest full outcome never passes 31%.
- **A name containing "Orion" is likely in only one of the three.** If the body is older than Orion, or wider than it, its
  name probably comes from something else.
- **Canon leans toward wider work without proving it.** It calls Orion Node 7 of 9 in an orbital chain. No source says who
  built the other nodes, or whether they are crewed sites.

Only one of the six real renamings followed a new facility's name, so the 3% to 11% rests on a single case. Reproduce with
`python simulation/l1_builder_lineage.py`. The result is recorded in
`simulation/receipts/ORION_L1__RECEIPT__BUILDER_LINEAGE__v1.0__2026-12-24.json`.

## A recovered founding story

On 24 June 2025 the Pilot asked ChatGPT to backfill how the station came to exist. The Pilot rejected the first draft,
which had a "Galactic Union" funder, because it mixed L2 into L1. They approved an Earth-based multinational origin in its
place, then told ChatGPT to proceed after each part of the story below. **ChatGPT wrote the names and dates; the Pilot accepted
them in general terms and never typed them.** The search also covered the history of five project repositories, their
archives and Google Drive, and found no other named builder.

| Recovered claim | Against the simulation and the records |
| --- | --- |
| The Global Cooperative Scientific Initiative (GCSI) built Orion with academic, private, governmental and ethics members | Nothing contradicts it. Several sponsors is also the likelier history in the funding runs |
| It was founded in the late 21st century and existed by 2080 | Fits. For platforms to fly in 2081, work had to begin between about 2070 and 2078 |
| First platforms in 2081 | Fits. It follows Project Reflex (2038) |
| Station activated on 12 April 2084 | Fits only as a working core, and only with at least 800 builders and 960 launches a year |
| Global recruitment opens in 2086 | Fits. The first crew could live aboard from 2085 at the earliest |
| Site at Earth-Moon L2 | Fits the canon ruling of a Lagrange point, which does not say which one |

- **The whole station was not finished in 2084.** Full mass comes between about 2086 and 2148, depending on the pace.
- **It agrees with the dossier's 2147 date** except in the slowest builds, which end about a year later.
- **It cannot be squared with the 2023 to 2025 dates** in the fleet records and the readout. Two accounts now place the
  station after 2038 and none of the builder accounts places it in the 2020s.
  The [next section](#one-station-two-ways-of-dating-it) resolves this.
- **The name is recovered, not derived.** It belongs to a body with wider work, whose name would leave out the station in
  every simulated founding, against 13% for a body founded for one station. That makes the name ordinary. It does not
  prove it.
- **The present name is less certain.** At the rate real bodies are renamed, one founded by 2080 still has its first name
  in 2147 in 56% of runs.

The export also contains a "Galactic Union Research Accord", written the next day. It repeats the wording the Pilot had
just rejected and was never accepted, so it is set aside. The nine-node chain has no named builder anywhere, and
[LAYER_ARCHITECTURE.md](LAYER_ARCHITECTURE.md) describes it as a simulation network, so it may never have been built hardware.

Reproduce with `python simulation/l1_builder_history.py`. The result is recorded in
`simulation/receipts/ORION_L1__RECEIPT__BUILDER_RECOVERED_HISTORY__v1.0__2026-12-24.json`.

## How the 2020s dates and the 2081 build are both true

The Pilot, 24 December 2026: "the current iteration of Orion Station that exists in 2026 could be a prototype built by an
organization that has access to technology that they have successfully kept secret."

So Orion has two iterations. The prototype stands now, which is what the 2023 to 2026 records describe. The station this
simulation builds flies its first platforms in 2081. The project knows the whole progression, and the crew "simply exist
wherever we look", so crew dates do not limit the timeline. No date is edited or converted.

| Reading | Fits the build | Fits a crew member's career |
| --- | --- | --- |
| One station on one calendar | No, 0 of 8 teams | Yes |
| Add 122 years to the 2020s dates | Yes, 7 of 8 teams | No, she would join at 151 |
| A secret prototype now, the station from 2081 | Yes | Yes |

- **The prototype's builder is `UNKNOWN`.** The Global Cooperative Scientific Initiative is recorded only for the later
  station. No record says the two are the same body.
- **When it was begun is `UNKNOWN`.** With the simulated teams and ordinary launches, work would have started by 2014 at
  the latest. Secret technology could shorten that.
- **The 122 years is not a rule.** It is only the gap between the two dates the v2.6 dossier gives itself, 9 November 2025
  and Earth Synclock 2147.312.

Reproduce with `python simulation/l1_builder_calendar.py`. The result is recorded in
`simulation/receipts/ORION_L1__RECEIPT__BUILDER_CALENDAR__v1.0__2026-12-24.json`.

## What kind of body could have built the prototype in secret

The records name four firms that equip the 2020s station, and none is recorded as its builder. So the simulation asks what
kind of body could have built it and stayed hidden. It runs the same builds and gives each person who knows a small
yearly chance of exposing the work, using published rates.

**The launches are harder to hide than the people.** Every ordinary build needs about 3,200 to 3,800 launches. That is 43% to 51%
of the 7,431 orbital launch attempts on public record since 1957. The busiest year on record had 329.

| Labor per tonne | Most people at once | Odds of secrecy, everyone knows | One in ten knows | One in a hundred knows |
| --- | --- | --- | --- | --- |
| Like an aircraft carrier | 2,100 to 18,800 | 77% to 86% | 97% to 98% | over 99% |
| 10 times that | 17,700 to 159,000 | 20% to 31% | 85% to 88% | 98% to 99% |
| 100 times that | 173,000 to 1.6 million | 1% or less | 22% to 34% | 86% to 88% |

These use the lowest published leak rate. At the highest one, no build keeps better than even odds unless one person in a
hundred knows, and then only at carrier-like labor.

At the lowest rate, about 1,260 people can know for 10 years, or 420 for 30 years, with a 95% chance of holding.

What follows, `INFERRED_FROM_CANON` and the prototype reading:

- The secret technology most likely covers how the mass got to orbit, or a source of mass off Earth. Thousands of ordinary
  rocket launches would have been seen.
- A large workforce is possible only if few of its members knew what they were building.
- **The builder's name is still `UNKNOWN`.** This describes a kind of body. It does not identify one.

Reproduce with `python simulation/l1_prototype_secrecy.py`. The result is recorded in
`simulation/receipts/ORION_L1__RECEIPT__PROTOTYPE_SECRECY__v1.0__2026-12-24.json`.

## Limits

- The real foundings were chosen by hand, and sorting them into one facility or wider work is a judgment. CERN and ILL are
  arguable. The list is small and mostly European and American.
- Delegates copy precedent. The simulation shows how such bodies tend to be named and cannot invent an unusual name.
- The funding result depends on assumed replacement times and an assumed 50% funding floor.
- Nothing in the simulation supplies a name, members, site or founding year. Those come only from the recovered story.
  Individual founders, officers and headquarters are `UNKNOWN`.
- Only Earth supply is modeled. Codex's lunar supply option would cut Earth launches.
- The split of mass between assemblies is unknown. Three splits were tried, and the livable-core result holds in each.
- Hiring speed, launch losses, gate failures, yard mass and staff overheads are assumptions listed in the model file.
- Money is not modeled.
- The published leak rates come only from secrets that got out, so they may be too high. The secrecy odds cover the build
  and leave out the years of running the prototype, which would lower them.

## Sources outside the project

- [Grimes 2016](https://pmc.ncbi.nlm.nih.gov/articles/PMC4728076/) and its
  [correction](https://pmc.ncbi.nlm.nih.gov/articles/PMC4773114/): how fast shared secrets leak
- [Orbital launches by year](https://datahub.io/core/orbital-launches), from J. McDowell's catalog
- [GAO-17-575](https://www.gao.gov/assets/gao-17-575.pdf), Table 5: 49.0 million labor hours for CVN 78 (estimated)
- [GlobalSecurity](https://www.globalsecurity.org/military/systems/ship/cvn-78-specs.htm): about 100,000 long tons
- [The Planetary Society](https://www.planetary.org/space-missions/apollo): 400,000 people at Apollo's peak
- [NASA](https://www.nasa.gov/international-space-station/space-station-facts-and-figures/): 42 assembly flights
- [CERN](https://en.wikipedia.org/wiki/CERN) and
  [NASA's 1988 naming memo](https://spaceflighthistory.blogspot.com/2016/09/naming-space-station-1988.html) on names and
  languages. Each real founding carries its own source in `config/l1_founding_cases.json`
