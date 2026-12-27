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


def read_culture(answers: Iterable[SurveyAnswer], department: Optional[HRDepartment] = None) -> CultureReport:
    """Average consented answers for each charter value, hiding any group that is too small."""
    config = (department or load_department()).config
    policy = config["culture_survey"]
    minimum = policy["minimum_group"]
    latest = {answer.respondent: answer for answer in answers}
    agreed = [answer for answer in latest.values() if answer.consented]
    scores: Dict[str, Optional[float]] = {}
    for value in config["charter"]["values"]:
        given: List[float] = [answer.values[value] for answer in agreed if value in answer.values]
        if any(not 0 <= score <= 1 for score in given):
            raise ValueError(f"Answers for {value} must lie between 0 and 1")
        scores[value] = round(fmean(given), 3) if len(given) >= minimum else None
    measured = [value for value, score in scores.items() if score is not None]
    return CultureReport(
        scores=scores,
        concerns=tuple(value for value in measured if (scores[value] or 0) < policy["concern_below"]),
        respondents=len(agreed) if len(agreed) >= minimum else None,
        status="measured" if measured else "unmeasured",
        note=f"A value is reported only when at least {minimum} people agreed to share an answer.",
    )
