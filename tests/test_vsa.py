import numpy as np
import pytest

from modules.symbolic_core.vsa import SymbolicVector, encode_symbol, similarity


def test_symbolic_vector_encoding():
    sv1 = SymbolicVector.from_symbol("alpha")
    sv2 = SymbolicVector.from_symbol("alpha")
    sv3 = SymbolicVector.from_symbol("beta")
    assert np.allclose(sv1.vector, sv2.vector), "Encoding should be deterministic for same symbol."
    assert not np.allclose(sv1.vector, sv3.vector), "Different symbols should have different encodings."


def test_symbolic_vector_similarity():
    sv1 = SymbolicVector.from_symbol("alpha")
    sv2 = SymbolicVector.from_symbol("alpha")
    sv3 = SymbolicVector.from_symbol("beta")
    sim_same = similarity(sv1.vector, sv2.vector)
    sim_diff = similarity(sv1.vector, sv3.vector)
    assert sim_same > sim_diff, "Similarity should be higher for same symbol."


def test_symbolic_vector_bind_superpose():
    sv1 = SymbolicVector.from_symbol("alpha")
    sv2 = SymbolicVector.from_symbol("beta")
    bound = sv1.bind(sv2)
    superposed = sv1.superpose(sv2)
    expected = [int(x) for x in np.multiply(sv1.vector, sv2.vector)]
    assert bound.vector == expected
    assert len(superposed.vector) == sv1.dim
    assert set(superposed.vector).issubset({-1, 1})
    assert similarity(superposed.vector, sv1.vector) > similarity(sv1.vector, sv2.vector)


def test_bipolar_superpose_keeps_both_operands():
    """Ties used to take the left element, so the result was always just the left vector."""
    left, right = SymbolicVector.from_symbol("alpha"), SymbolicVector.from_symbol("beta")
    combined = left.superpose(right)
    base = similarity(left.vector, right.vector)
    assert similarity(combined.vector, left.vector) > base + 0.2
    assert similarity(combined.vector, right.vector) > base + 0.2
    assert combined.vector == right.superpose(left).vector


def test_bind_is_self_inverse_for_bipolar():
    """Regression for #623: bind() raised TypeError on list vectors."""
    sv1 = SymbolicVector.from_symbol("alpha", dim=64)
    sv2 = SymbolicVector.from_symbol("beta", dim=64)
    assert sv1.bind(sv2).bind(sv2).vector == sv1.vector


def test_binary_bind_is_xor_and_superpose_is_or():
    a = SymbolicVector(symbol="a", dim=4, vector=[0, 1, 1, 0], vector_type="binary")
    b = SymbolicVector(symbol="b", dim=4, vector=[1, 1, 0, 0], vector_type="binary")
    assert a.bind(b).vector == [1, 0, 1, 0]
    assert a.superpose(b).vector == [1, 1, 1, 0]


def test_real_superpose_is_sum_and_results_are_validated():
    a = SymbolicVector(symbol="a", dim=3, vector=[0.5, -1.0, 2.0], vector_type="real")
    b = SymbolicVector(symbol="b", dim=3, vector=[0.5, 1.0, -1.0], vector_type="real")
    assert a.superpose(b).vector == [1.0, 0.0, 1.0]
    with pytest.raises(ValueError):
        a.from_vector(np.array([1.0, 2.0]))


def test_bind_rejects_mismatched_vectors():
    a = SymbolicVector.from_symbol("a", dim=8)
    with pytest.raises(ValueError):
        a.bind(SymbolicVector.from_symbol("b", dim=16))
    with pytest.raises(ValueError):
        a.superpose(SymbolicVector.from_symbol("b", dim=8, vector_type="binary"))


def test_encode_symbol_utility():
    vec = encode_symbol("gamma")
    assert isinstance(vec, list)
    assert len(vec) == 512


def test_similarity_utility():
    v1 = encode_symbol("a")
    v2 = encode_symbol("a")
    v3 = encode_symbol("b")
    assert similarity(np.array(v1), np.array(v2)) > similarity(np.array(v1), np.array(v3))


def test_symbolicvector_pydantic_validation():
    # Valid vector
    sv = SymbolicVector(symbol="test", dim=4, vector=[-1, 1, -1, 1])
    assert sv.symbol == "test"
    # Invalid vector length
    with pytest.raises(ValueError):
        SymbolicVector(symbol="fail", dim=3, vector=[-1, 1])
    # Serialization roundtrip
    data = sv.to_json()
    sv2 = SymbolicVector.from_json(data)
    assert sv2 == sv
    # Flexible vector types
    sv_bin = SymbolicVector.from_symbol("bin", dim=4, vector_type="binary")
    assert set(sv_bin.vector).issubset({0, 1})
    sv_real = SymbolicVector.from_symbol("real", dim=4, vector_type="real")
    import numpy as np

    assert all(isinstance(x, float) or isinstance(x, np.floating) for x in sv_real.vector)
