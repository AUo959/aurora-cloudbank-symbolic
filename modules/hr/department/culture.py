"""Culture and welfare as patterns in agreed answers, never as a score on a person."""

from __future__ import annotations

from dataclasses import dataclass
from statistics import fmean
from typing import Dict, Iterable, List, Mapping, Optional, Tuple

from .department import HRDepartment, load_department


@dataclass(frozen=True)
class SurveyAnswer:
    """One person's answers from 0 to 1, with whether they agreed to their use."""

    respondent: str
    consented: bool
    values: Mapping[str, float]


@dataclass(frozen=True)
class CultureReport:
    """Group results. None means that too few people answered to say anything."""

    scores: Dict[str, Optional[float]]
    concerns: Tuple[str, ...]
    respondents: Optional[int]
    status: str
    note: str


def _agreed_answers(answers: Iterable[SurveyAnswer]) -> List[SurveyAnswer]:
    """Keep each person's latest answer, and only when they agreed to its use."""
    latest = {answer.respondent: answer for answer in answers}
    return [answer for answer in latest.values() if answer.consented]


def _group_score(value: str, agreed: List[SurveyAnswer], minimum: int) -> Optional[float]:
    """Average one charter value, or return None when too few people answered it."""
    given = [answer.values[value] for answer in agreed if value in answer.values]
    if any(not 0 <= score <= 1 for score in given):
        raise ValueError(f"Answers for {value} must lie between 0 and 1")
    return round(fmean(given), 3) if len(given) >= minimum else None


def _low_values(measured: Mapping[str, float], threshold: float) -> Tuple[str, ...]:
    """Name the measured charter values that score below the concern threshold."""
    return tuple(value for value, score in measured.items() if score < threshold)


def read_culture(answers: Iterable[SurveyAnswer], department: Optional[HRDepartment] = None) -> CultureReport:
    """Average consented answers for each charter value, hiding any group that is too small."""
    config = (department or load_department()).config
    policy = config["culture_survey"]
    minimum = policy["minimum_group"]
    agreed = _agreed_answers(answers)
    scores = {value: _group_score(value, agreed, minimum) for value in config["charter"]["values"]}
    measured = {value: score for value, score in scores.items() if score is not None}
    return CultureReport(
        scores=scores,
        concerns=_low_values(measured, policy["concern_below"]),
        respondents=len(agreed) if len(agreed) >= minimum else None,
        status="measured" if measured else "unmeasured",
        note=f"A value is reported only when at least {minimum} people agreed to share an answer.",
    )
