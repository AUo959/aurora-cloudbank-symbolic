# L3 framework evaluation contract and Glyphon Phase 1 (#1532)

- Contract: `src/entities/framework_evaluation.py`
- Glyphon: `src/entities/glyphon.py`
- Tests: `tests/test_glyphon_phase1.py`

## Contract

`FrameworkRequest` carries:

- the framework, request ID and operation type;
- the explicit input state;
- the layer context, plus source and policy references.

`FrameworkEvaluation` returns:

- one of `pass`, `caution`, `fail`, `not_applicable` or `insufficient_evidence`;
- findings ordered by kind and a content-derived ID, each naming the exact input field and source behind it;
- recommendations;
- a receipt that hashes the request and the result.

`mutation_performed` and `authorizes_l1_action` are always false. An evaluation is advisory and never takes the place of L1 relay verification or human authorization in the Triplex order. `confidence` is null in Phase 1, because no calibrated measure exists yet. The historical accuracy figures in older Phase 6 documents are not imported.

## Glyphon Phase 1

Glyphon compares supplied `prior` and `current` semantic records (term, meaning and source reference), using optional `mappings` for known renames:

| Finding | Severity | When |
| --- | --- | --- |
| `unchanged` | info | Same term, same normalized meaning |
| `known_rename` | info | A mapping renames the term and the meaning is unchanged |
| `meaning_changed` | caution | Same term, different meaning |
| `rename_with_meaning_change` | caution | Mapped rename whose meaning also changed |
| `unexplained_removal` | caution | A prior term is gone with no mapping; the status becomes `insufficient_evidence` |
| `new_term` | info | A current term that no prior term or mapping accounts for |

Meaning is compared as whitespace- and case-normalized text only. Glyphon keeps both versions in each finding and rewrites nothing. An operation outside the semantic set returns `not_applicable`.

`get_glyphon()` sits beside `get_axiomera()` and `get_caelion()`. It is not wired into the Triplex handshake: adding it to every operation is a later policy decision, as #1532 says.

## Still open on #1532

- Phase 0 overlap map against existing drift, ethics and provenance tools.
- Sentari, Velatrix and Harmion evaluators.
- An Axiomera and Caelion compatibility review against this contract.
