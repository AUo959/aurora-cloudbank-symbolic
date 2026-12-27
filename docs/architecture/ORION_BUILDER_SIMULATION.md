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
| What it cost and who could pay | `config/l1_builder_funding.json`, `simulation/l1_builder_funding.py` |
| When its architect drew it | `config/l1_architect_window.json`, `simulation/l1_architect_window.py` |
| Real foundings it draws on | `config/l1_founding_cases.json` |
| Source tests | `simulation/l1_builder_adjudication.py` |
| Recorded results | `simulation/receipts/ORION_L1__RECEIPT__BUILDER_INSTITUTION__v1.0__2026-12-24.json` |
| Tests | `tests/test_l1_builder_simulation.py`, `tests/test_l1_builder_lineage.py`, `tests/test_l1_builder_history.py`, `tests/test_l1_builder_calendar.py`, `tests/test_l1_prototype_secrecy.py`, `tests/test_l1_builder_funding.py`, `tests/test_l1_architect_window.py` |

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
| 60 | 69 to 79 | 1,700 / 17,000 / 173,000 |
| 120 | 34 to 46 | 2,200 / 22,000 / 222,000 |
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
| None | 0% | 27% to 34% |
| Half | 41% to 44% | 16% to 18% |
| All | 85% to 86% | 25% to 33% |

**No name is derived.** A name would count at 90% of foundings, and no case comes near it. The word for the kind of body is
the least certain part: "Consortium" never passes 12%, and the word changes during the build in 10% to 45% of runs.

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

| Clock | Project Reflex | Station described | Years between | Room for a 16 to 79 year build? |
| --- | ---: | ---: | ---: | --- |
| The dossier's own date, Earth Synclock 2147.312 | 2038 | 2147 | 109 | Yes, with 30 to 93 years spare |
| Fleet records and the technical readout | 2038 | 2025 | -13 | No |

The dossier agrees with itself. The lineage fails only when its 2038 is set beside the 2023 to 2025 dates of the fleet
records and the readout. Reading 2147 as a calendar year is an inference, and nothing here shows which clock is right. The
clocks are not merged, and no date is changed.

Three histories were run on the dossier's clock, 3,000 runs each:

| History | Named after Orion | Named after Reflex | Neither |
| --- | ---: | ---: | ---: |
| Founded for Reflex, then builds Orion | 3% to 9% | 79% to 84% | 11% to 14% |
| A new body founded for Orion | 86% to 87% | 0% | 13% to 14% |
| A body founded for the whole nine-node chain | 3% to 12% | 0% | 88% to 97% |

- **No history settles a name.** The commonest full outcome never passes 31%.
- **A name containing "Orion" is likely in only one of the three.** If the body is older than Orion, or wider than it, its
  name probably comes from something else.
- **Canon leans toward wider work without proving it.** It calls Orion Node 7 of 9 in an orbital chain. No source says who
  built the other nodes, or whether they are crewed sites.

Only one of the six real renamings followed a new facility's name, so the 3% to 12% rests on a single case. Reproduce with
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

**The launches are harder to hide than the people.** Every ordinary build needs about 3,200 to 3,800 launches. That is 44% to 52%
of the 7,431 orbital launch attempts on public record since 1957. The busiest year on record had 329.

| Labor per tonne | Most people at once | Odds of secrecy, everyone knows | One in ten knows | One in a hundred knows |
| --- | --- | --- | --- | --- |
| Like an aircraft carrier | 2,100 to 18,800 | 77% to 86% | 97% to 98% | over 99% |
| 10 times that | 17,700 to 159,000 | 20% to 30% | 85% to 88% | 98% to 99% |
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

## What it cost, and who could have paid

No record gives Orion's cost, its budget or its funder. So the simulation prices the same builds at real 2020s prices,
then runs them again with sponsors who pay in each year. Hiring and launches wait when the money runs short.

The build uses 400 builders and up to 240 launches a year. Ground work costs $272 an hour, which is what the carrier
CVN 78 cost for each hour of labor, materials included.

| Labor per tonne | Launches at $18.5 million (SpaceX's target) | At $90 million (a reported contract) | At $270 million (Falcon 9 rates) |
| --- | --- | --- | --- |
| Like an aircraft carrier | $77 billion | $309 billion | $895 billion |
| 10 times that | $192 billion | $425 billion | $1.0 trillion |
| 100 times that | $1.4 trillion | $1.6 trillion | $2.2 trillion |

**The price of a launch decides most of it**, except at 100 times carrier labor, where ground work costs more.

The dossier has the station standing in 2147, 66 years after the first platforms. Each group below pays what real sponsors
of its kind pay, and members leave at 2% a year and are replaced. The last column counts the nine cost cases in which the
whole station stands in time in all three runs.

| Sponsors | Together, a year | On time |
| --- | --- | --- |
| Four large space agencies | $16.4 billion | 5 of 9 |
| One agency, a laboratory member, a foundation and a university | $5.4 billion | 2 of 9 |
| The same without the agency | $1.6 billion | 1 of 9 |
| Twenty laboratory members | $5.8 billion | 3 of 9 |
| Eight agencies and eight others | $36.1 billion | 9 of 9 |

- **Government money has to carry it.** Foundations and universities alone finish in time only if launches cost a fifth of
  today's best contract and labor is no harder than on a ship.
- **Opening in 2084 is the dearest part.** A working core 39 months after the first platforms costs at least $7.8 billion a
  year, and at least $29 billion at the contract price. All civil space budgets together were $63.7 billion in 2025.
- **Running it is cheap beside building it.** About 470 t of supplies a year needs 16 launches: $0.3 to $4.3 billion a
  year. Staff and research are extra. The International Space Station's upkeep alone is about $1 billion a year.
- **The funder is still `UNKNOWN`.** Canon names four GCSI members and does not say what kind each one is. If there were
  only four, `INFERRED_FROM_CANON`, some of them most likely brought in several governments each.

Reproduce with `python simulation/l1_builder_funding.py`. The result is recorded in
`simulation/receipts/ORION_L1__RECEIPT__BUILDER_FUNDING__v1.0__2026-12-26.json`.

## When Varya Lin drew it, and for whom

Canon says Varya Lin designed the station's core structural logic before Orion was crewed, as an architect outside the
crew, and that in April 2026 she still had the napkin sketch. It leaves the date and the client `UNKNOWN`. The build
cannot say when she drew it. It can say the last moment the drawing could still have shaped the core.

| Record of people aboard the prototype | Core design settled by, ordinary launches | If secret technology removed every launch limit |
| --- | --- | --- |
| A fleet engineer joins in 2023 (reference tier) | 2019 | 2020 |
| A breach is repaired with people aboard, December 2024 | 2020 | 2021 |

What follows, `INFERRED_FROM_CANON`, taking the record dates as written:

- **She drew it by about 2021 at the latest.** Even with unlimited launches, the core has to be designed about four years
  before anyone can live aboard. That lead comes from 20 seeds, because
  three seeds can miss the quickest build and shift the date by a year. Slower builds push the date back further, and nothing sets an earliest year.
- **She drew it for the prototype, not the later station.** The sketch exists 55 years before the first platforms of 2081
  and decades before the GCSI was founded, so the GCSI cannot have commissioned it.
- **The records agree with each other.** The design comes at least four years before her first crew record in July 2025,
  which fits an architect who joined later and a sketch she has carried "for years".
- **Her client is whoever built the prototype, still `UNKNOWN`.** The later station inherited her design.

Reproduce with `python simulation/l1_architect_window.py`. The result is recorded in
`simulation/receipts/ORION_L1__RECEIPT__ARCHITECT_WINDOW__v1.0__2026-12-26.json`.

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
- Prices are today's, from ships and rockets of the 2020s. Costs in 2081 are `UNKNOWN`.
- Building quarters and flights for the orbital builders are not priced, so the build costs are low figures.
- Foundations and universities are assumed to give at most the 16% of their spending that NASA gives its station.
- The published leak rates come only from secrets that got out, so they may be too high. The secrecy odds cover the build
  and leave out the years of running the prototype, which would lower them.

## Sources outside the project

- [Grimes 2016](https://pmc.ncbi.nlm.nih.gov/articles/PMC4728076/) and its
  [correction](https://pmc.ncbi.nlm.nih.gov/articles/PMC4773114/): how fast shared secrets leak
- [Orbital launches by year](https://datahub.io/core/orbital-launches), from J. McDowell's catalog
- [Congressional Research Service](https://www.everycrsreport.com/files/2025-12-04_RS20643_accbb0d19ad496383402bd15bbb143ea2f657c1e.html): CVN 78 cost $13,316.5 million
- [Contrary Research](https://research.contrary.com/report/breaking-down-the-orbital-launch-market) and
  [The Motley Fool](https://www.fool.com/investing/2026/03/21/how-much-will-a-spacex-starship-launch-cost/): launch prices
- [NASA Inspector General](https://oig.nasa.gov/wp-content/uploads/2024/09/ig-24-020.pdf),
  [CERN](https://fap-dep.web.cern.ch/rpc/2024-annual-contributions-cern-budget),
  [Wellcome](https://wellcome.org/insights/articles/wellcome-annual-report-and-financial-statements-202425) and
  [NCSES](https://ncses.nsf.gov/pubs/nsf26304/assets/data-tables/tables/nsf26304-tab006.pdf): what each kind of sponsor pays
- [Novaspace](https://nova.space/press-release/global-space-spending-reaches-137b-marking-a-defense-led-era/): world space budgets
- [GAO-17-575](https://www.gao.gov/assets/gao-17-575.pdf), Table 5: 49.0 million labor hours for CVN 78 (estimated)
- [GlobalSecurity](https://www.globalsecurity.org/military/systems/ship/cvn-78-specs.htm): about 100,000 long tons
- [The Planetary Society](https://www.planetary.org/space-missions/apollo): 400,000 people at Apollo's peak
- [NASA](https://www.nasa.gov/international-space-station/space-station-facts-and-figures/): 42 assembly flights
- [CERN](https://en.wikipedia.org/wiki/CERN) and
  [NASA's 1988 naming memo](https://spaceflighthistory.blogspot.com/2016/09/naming-space-station-1988.html) on names and
  languages. Each real founding carries its own source in `config/l1_founding_cases.json`
