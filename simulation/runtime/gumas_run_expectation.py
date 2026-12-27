"""What a finished GUMAS run was expected to give, and whether its result was surprising.

An expectation holds the results of the same battle or galaxy on other seeds, run by the same engine.
The seed is then the only difference, so ranking the recorded run among them measures how unusual it is.
It says nothing about why, and a surprising result can still be luck.

It is a file of its own because a run record's fields are fixed: an Aurora that has not been updated
would refuse a record with a new one. Never canon, and never L1 facts.

Standard library only: Aurora's home copies this file from the simulation.
"""

from __future__ import annotations

import hashlib
import json
from math import sqrt
from pathlib import Path
from statistics import fmean, median, pstdev
from typing import Any, Mapping, NamedTuple, Sequence

from simulation.runtime.gumas_run_record import (
    CANON_STATUS, MAX_ITEMS, MAX_TEXT, ROOT, SAME_COMMIT, RunRecordError, _COMMIT, _RUN_ID, _SHA256, _exact,
    _is_date, _require, _text,
)

SCHEMA = "aurora.gumas_run_expectation.v1"
# Not beside the records: an older Aurora would read every JSON file there as a record.
EXPECTATIONS_DIR = ROOT / "simulation" / "runs" / "gumas" / "expectations"
MAX_BYTES = 65_536
MIN_RUNS = 19  # with fewer, even the most extreme run cannot reach the bar below
MAX_RUNS = 500
SURPRISING = 0.05  # as unusual as at most 1 run in 20 of the same setup
USUAL = 0.9  # the middle share of the other runs that is called usual
STANDS_OUT = 3  # how many measures to name

_FIELDS = {
    "schema", "run_id", "result_sha256", "layer", "canon_status", "basis", "made_on", "made_by", "seeds", "results",
}
Plain = (str, int, float, bool, type(None))


class Departure(NamedTuple):
    """How far one measured value lies from what the other runs gave."""

    measure: str
    value: Any
    distance: float


def result_sha256(record: Mapping[str, Any]) -> str:
    """Identify a record's measured result, so an expectation cannot be read against a corrected one."""
    text = json.dumps(record["what_happened"]["measured"], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _check_made_by(made_by: Any) -> None:
    _exact(made_by, {"repository", "commit", "clean", "command"}, "made_by")
    _text(made_by["repository"], "made_by.repository")
    _text(made_by["command"], "made_by.command")
    commit = made_by["commit"]
    _require(commit == SAME_COMMIT or (isinstance(commit, str) and bool(_COMMIT.match(commit))), "made_by.commit")
    _require(made_by["clean"] in (True, False), "made_by.clean is not true or false")


def _check_results(results: Any, runs: int) -> None:
    _require(isinstance(results, dict) and 0 < len(results) <= MAX_ITEMS, "results is not a small mapping")
    for name, values in results.items():
        _text(name, "results")
        _require(isinstance(values, list) and len(values) == runs, "results does not hold one value for each seed")
        for value in values:
            _require(isinstance(value, Plain), "results holds a nested value")
            _require(not isinstance(value, str) or len(value) <= MAX_TEXT, "results holds long text")
            _require(not isinstance(value, float) or abs(value) < float("inf"), "results holds a value out of range")


def validate(expectation: Any) -> dict[str, Any]:
    """Return the expectation unchanged, or raise naming the first field that breaks the contract."""
    _exact(expectation, _FIELDS, "expectation")
    _require(expectation["schema"] == SCHEMA, "schema is not the supported version")
    run_id, digest, seeds = (expectation[name] for name in ("run_id", "result_sha256", "seeds"))
    _require(isinstance(run_id, str) and bool(_RUN_ID.match(run_id)), "run_id is not a plain name")
    _require(isinstance(digest, str) and bool(_SHA256.match(digest)), "result_sha256")
    _require(expectation["layer"] == "L2", "layer is not L2")
    _require(expectation["canon_status"] == CANON_STATUS, "canon_status claims more than a simulation instance")
    _require(expectation["basis"] == "other_seeds", "basis is unknown")
    _require(_is_date(expectation["made_on"]), "made_on is not a date")
    _check_made_by(expectation["made_by"])
    _require(isinstance(seeds, list) and MIN_RUNS <= len(seeds) <= MAX_RUNS, "seeds is not a list of enough runs")
    _require(all(isinstance(seed, str) and seed.isdecimal() for seed in seeds), "seeds holds something else")
    _require(len(set(seeds)) == len(seeds), "seeds holds a seed twice")
    _check_results(expectation["results"], len(seeds))
    return expectation


def build(
    record: Mapping[str, Any], own_seed: int, others: Mapping[int, Mapping[str, Any]], *, made_on: str,
    made_by: Mapping[str, Any],
) -> dict[str, Any]:
    """Set down what the same setup gave on other seeds: *others* maps each seed to its measured result."""
    _require(own_seed not in others, "the recorded run cannot be part of its own expectation")
    measured = record["what_happened"]["measured"]
    _require(all(set(other) == set(measured) for other in others.values()), "the runs did not measure the same things")
    return validate({
        "schema": SCHEMA, "run_id": record["run_id"], "result_sha256": result_sha256(record), "layer": "L2",
        "canon_status": CANON_STATUS, "basis": "other_seeds", "made_on": made_on, "made_by": dict(made_by),
        "seeds": [str(seed) for seed in others],
        "results": {name: [other[name] for other in others.values()] for name in measured},
    })


def dumps(expectation: Mapping[str, Any]) -> str:
    """Write a valid expectation in its one stable form, one measure to a line."""
    fields = {**validate(expectation)}
    results = fields.pop("results")
    lines = [f"  {json.dumps(name)}: {json.dumps(fields[name], sort_keys=True)}" for name in sorted(fields)]
    columns = ",\n".join(f"    {json.dumps(name)}: {json.dumps(results[name])}" for name in sorted(results))
    text = "{\n" + ",\n".join([*lines, f'  "results": {{\n{columns}\n  }}']) + "\n}\n"
    _require(len(text.encode("utf-8")) <= MAX_BYTES, "expectation is too large")
    return text


def load(path: Path) -> dict[str, Any]:
    """Read one expectation file, refusing anything oversized or outside the contract."""
    with Path(path).open("rb") as handle:
        content = handle.read(MAX_BYTES + 1)
    _require(len(content) <= MAX_BYTES, "expectation is too large")
    try:
        data = json.loads(content)
    except (ValueError, RecursionError) as exc:
        raise RunRecordError("expectation is not readable JSON") from exc
    return validate(data)


def publish(expectation: Mapping[str, Any], folder: Path = EXPECTATIONS_DIR) -> Path:
    """Put an expectation where Aurora looks; it reaches them once it is on main."""
    text = dumps(expectation)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{expectation['run_id']}.json"
    target.write_text(text, encoding="utf-8")
    return target


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _distances(values: Sequence[Any]) -> list[float]:
    """Return how far each value lies from the rest, in standard deviations.

    A value that is not a number counts by its share of the runs, on the same scale: the standard
    distance of a yes/no measure whose "yes" has that share.
    """
    if all(_is_number(value) for value in values):
        centre, spread = fmean(values), pstdev(values)
        return [abs(value - centre) / spread if spread else 0.0 for value in values]
    names = [json.dumps(value) for value in values]
    shares = [names.count(name) / len(names) for name in names]
    return [sqrt((1 - share) / share) for share in shares]


def _describe(departure: Departure, others: Sequence[Any]) -> dict[str, Any]:
    """Set one departing value beside what the other runs gave."""
    found = {"measure": departure.measure, "value": departure.value}
    if not (_is_number(departure.value) and all(_is_number(value) for value in others)):
        same = sum(value == departure.value and type(value) is type(departure.value) for value in others)
        return {**found, "others_with_this_value": same}
    ordered, tail = sorted(others), int(len(others) * (1 - USUAL) / 2)
    low, high = ordered[tail], ordered[-1 - tail]
    return {**found, "usual_from": low, "usual_to": high, "middle": round(median(ordered), 4)}


def _is_unusual(found: Mapping[str, Any], runs: int) -> bool:
    if "others_with_this_value" in found:
        return found["others_with_this_value"] / runs <= 1 - USUAL
    return not found["usual_from"] <= found["value"] <= found["usual_to"]


def _check_pair(record: Mapping[str, Any], expectation: Mapping[str, Any]) -> None:
    _require(expectation["run_id"] == record["run_id"], "the expectation belongs to another run")
    _require(expectation["result_sha256"] == result_sha256(record), "the expectation was made for an earlier result")
    _require(
        set(record["what_happened"]["measured"]) == set(expectation["results"]), "the expectation covers other measures"
    )


def _stands_out(
    measured: Mapping[str, Any], results: Mapping[str, Sequence[Any]], distances: Mapping[str, Sequence[float]]
) -> list[dict[str, Any]]:
    """Name the measures behind a surprise: the most extreme one, then others that are unusual themselves."""
    departures = [Departure(name, measured[name], column[0]) for name, column in distances.items()]
    ranked = sorted(departures, key=lambda departure: (-departure.distance, departure.measure))[:STANDS_OUT]
    first, *rest = [_describe(departure, results[departure.measure]) for departure in ranked]
    return [first, *(found for found in rest if _is_unusual(found, len(results[found["measure"]])))]


def compare(record: Mapping[str, Any], expectation: Mapping[str, Any]) -> dict[str, Any]:
    """Rank a finished run among the same setup on other seeds.

    Each run, the recorded one included, gets one score: the distance of its most extreme measure. All
    are scored alike, so the chance that luck alone calls a run surprising stays at or below the bar
    however many things were measured.
    """
    _check_pair(record, expectation)
    measured, results = record["what_happened"]["measured"], expectation["results"]
    distances = {name: _distances([measured[name], *results[name]]) for name in measured}
    scores = [max(column) for column in zip(*distances.values())]
    as_unusual = sum(score >= scores[0] - 1e-9 for score in scores)
    surprising = as_unusual / len(scores) <= SURPRISING
    return {
        "surprising": surprising,
        "runs_at_least_this_unusual": as_unusual,
        "runs_compared": len(scores),  # the recorded run and the others
        "stands_out": _stands_out(measured, results, distances) if surprising else [],
    }
