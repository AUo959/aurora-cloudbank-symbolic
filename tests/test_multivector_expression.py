"""Tests for parse_multivector scalar handling (lost PR #159, plan Phase 6 C12)."""

import pytest

pytest.importorskip("fastapi")
aurora_api = pytest.importorskip("api.aurora_api")

from modules.symbolic_core.geometric_algebra import GeometricAlgebra  # noqa: E402

parse_multivector = aurora_api.parse_multivector


@pytest.fixture
def blades():
    """Return the blades of a fresh algebra."""
    return GeometricAlgebra().blades


@pytest.mark.unit
@pytest.mark.parametrize(("expression", "expected"), [("2", 2.0), ("-1", -1.0), ("0.5", 0.5), ("-1.5 2", 0.5)])
def test_negative_and_decimal_scalars(expression, expected, blades):
    """Negative and decimal scalars parse and add."""
    assert parse_multivector(expression, blades) == pytest.approx(expected)


@pytest.mark.unit
def test_blades_and_scalars_mix(blades):
    """A blade plus a decimal scalar equals the same sum built directly."""
    assert str(parse_multivector("e1 0.5", blades)) == str(blades["e1"] + 0.5)


@pytest.mark.unit
@pytest.mark.parametrize("expression", ["e9", "nan", "inf", "-inf", "1e", "import"])
def test_invalid_tokens_are_rejected(expression, blades):
    """Unknown labels and non-finite or malformed numbers are refused."""
    with pytest.raises(ValueError):
        parse_multivector(expression, blades)
