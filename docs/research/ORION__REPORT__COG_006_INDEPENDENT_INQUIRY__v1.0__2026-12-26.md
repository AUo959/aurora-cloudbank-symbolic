# COG-006 • When should an investigator question a familiar diagnosis?

Exploratory L1 methods study | 2026-12-26 | CloudBank #1921 dependency | No canon or operational changes

The strongest result concerns access to evidence. In one ambiguous incident a second notebook shortened recovery by seven cases. The investigator could use those observations directly. This pilot gives little reason to attribute the gain to the colleague's judgment.

## Reproduction and scope

Run `python -m simulation.cog006_inquiry` and `python -m unittest discover -s tests -p 'test_cog*.py'` from CloudBank. Seeds 1–12 and 101–112 generate paired stable and changed runs of 60 cases each. Selective consultation was added after seeing the first four arms in both batches. All comparisons are exploratory.

COG-005 practice delivers 24 labeled examples per learner via isolated runtime receipts and restores learned prototypes. CMD_002 and CMD_001 serve as addresses only. The peer trains on seed + 500 and observes a separate case each round. All decisions after practice run offline. No crew biography, message delivery latency, duty burden or live institution is modeled.

The evaluator secretly permutes three sensor channels starting at a seeded case from 13 through 24. Stable controls share the same noise and causes. The investigator predicts before receiving the confirmed cause. Four errors in six cases open an inquiry, with six cases between inquiries. The investigator asks which reordering best explains the discrepancies, trying all six permutations. Each inquiry obtains 12 fresh calibration cases and tests all candidates on 12 separate fresh cases. A challenger needs two more correct than the incumbent. Ties favor earlier candidates in the code. The main stream alone counts toward accuracy.

Solo uses local evidence. Records adds a proposal derived from the peer's latest six observations using the investigator's own prototypes. Peer substitutes the peer's independently trained prototypes on that same notebook. Selective requests this opinion only when the best two local orderings differ by at most one correct case. Fixed never investigates. The triggers, question family and costs are designed into the experiment. The particular hypothesis and decision depend on experience. This demonstrates bounded inquiry and leaves open how an individual originates a genuinely new question.

## Changed runs

| Policy | Correct of 720, first / repeat | Inquiries | Requests | Mean cases to recovery |
|---|---:|---:|---:|---:|
| Fixed | 276 / 296 | 0 | 0 | 0 of 24 recovered |
| Solo | 540 / 552 | 28 | 0 | 4.33 |
| Records | 552 / 554 | 26 | 26 | 4.04 |
| Peer | 548 / 560 | 26 | 26 | 4.04 |
| Selective | 546 / 559 | 26 | 18 | 4.04 |

Counts pool both batches unless split. Every adaptive arm opened its first post-change inquiry within 1–7 cases and recovered in 24/24 runs. Count the first affected case as one. Recovery starts at the first of five consecutive post-feedback models decoding all three noiseless signals correctly. This evaluator-only proxy can precede reliable performance on noisy cases. Missing recoveries are omitted from delay lists. Accuracy covers the entire run including pre-change observations.

Stable runs produced six inquiries and one model change per adaptive arm. Fixed, solo and records scored 1,168/1,440 each. Peer and selective scored 1,169. Selective made five stable requests. Each inquiry consumes 24 additional labeled cases. Across changed runs solo consumed 672, selective 624 plus 18 consultations. Neither time nor money is implied.

## Audit one decision

Inspect `trial(4, (learn(instruments(4, 8)), learn(instruments(504, 8))), "selective", True)` with the module functions. At case 19, errors 16–19 left two local explanations tied. The proposed swap of channels 1 and 2 (zero based) scored 6/12, fresh calibration 6/12, the incumbent 1/12 and the peer 10/12. Direct records scored 11/12 in the paired arm. Solo accepted the swap and needed recalibration at case 26. This one incident accounts for the entire pooled recovery advantage.

## Institutional follow-up

Keep the originating discrepancy, rejected alternatives and validation outcome together in the research record. Compare delayed consultation against immediate notebook access on new seeds with drift outside the permutation family. Charge for time taken from the colleague's own work. Preserve failed and unanswered inquiries. Avoid assigning a researcher a personality or changing station procedure on this evidence.
