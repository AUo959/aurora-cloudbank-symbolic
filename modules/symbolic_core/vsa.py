"""
import hashlib
Vector Symbolic Architecture (VSA) utility for symbolic data encoding/decoding.
"""

import hashlib
from typing import Literal

import numpy as np
from pydantic import BaseModel, field_validator


class SymbolicVector(BaseModel):
    symbol: str
    dim: int = 512
    vector: list  # Accept any type for vector elements
    vector_type: Literal["bipolar", "binary", "real"] = "bipolar"

    @field_validator("vector")
    @classmethod
    def validate_vector(cls, v, info):
        dim = info.data.get("dim", 512)
        if len(v) != dim:
            raise ValueError(f"Vector length {len(v)} does not match dim {dim}")
        return v

    @classmethod
    def from_symbol(cls, symbol: str, dim: int = 512, vector_type: str = "bipolar"):
        h = hashlib.sha256(symbol.encode()).digest()
        rng = np.random.default_rng(int.from_bytes(h, "big"))
        if vector_type == "bipolar":
            vec = [int(x) for x in rng.choice([-1, 1], size=dim)]
        elif vector_type == "binary":
            vec = [int(x) for x in rng.choice([0, 1], size=dim)]
        elif vector_type == "real":
            arr = rng.normal(0, 1, size=dim)
            vec = [float(x) for x in arr.tolist()]
            return cls(symbol=symbol, dim=dim, vector=vec, vector_type=vector_type)
        else:
            raise ValueError(f"Unknown vector_type: {vector_type}")
        return cls(symbol=symbol, dim=dim, vector=vec, vector_type=vector_type)

    def to_json(self) -> dict:
        return self.model_dump()

    @classmethod
    def from_json(cls, data: dict) -> "SymbolicVector":
        return cls(**data)

    def similarity(self, other: "SymbolicVector") -> float:
        return float(np.dot(self.vector, other.vector) / self.dim)

    def __repr__(self):
        return f"SymbolicVector(symbol={self.symbol!r}, dim={self.dim})"

    def _check_compatible(self, other: "SymbolicVector", operation: str) -> None:
        if self.dim != other.dim:
            raise ValueError(f"Dimension mismatch in {operation}: {self.dim} != {other.dim}")
        if self.vector_type != other.vector_type:
            raise ValueError(f"Vector type mismatch in {operation}: {self.vector_type} != {other.vector_type}")

    def _derive(self, symbol: str, values: np.ndarray) -> "SymbolicVector":
        if self.vector_type == "real":
            vector = [float(x) for x in values.tolist()]
        else:
            vector = [int(x) for x in values.tolist()]
        return SymbolicVector(symbol=symbol, dim=self.dim, vector=vector, vector_type=self.vector_type)

    def bind(self, other: "SymbolicVector") -> "SymbolicVector":
        """Bind two vectors: elementwise product (bipolar, real) or XOR (binary)."""
        self._check_compatible(other, "binding")
        left, right = np.asarray(self.vector), np.asarray(other.vector)
        bound = np.bitwise_xor(left, right) if self.vector_type == "binary" else left * right
        return self._derive(f"({self.symbol})*({other.symbol})", bound)

    def _tie_signs(self, other: "SymbolicVector") -> np.ndarray:
        """Return the deterministic signs that settle ties, the same whichever vector comes first."""
        pair = ",".join(sorted((self.symbol, other.symbol)))
        return np.asarray(SymbolicVector.from_symbol(f"tie({pair})", self.dim, "bipolar").vector)

    def superpose(self, other: "SymbolicVector") -> "SymbolicVector":
        """Superpose two vectors.

        Bipolar: elementwise sum, then sign; a tie (opposite signs) takes a sign derived from both symbols, so
        the result stays in {-1, 1} and favours neither side. Binary: elementwise OR. Real: elementwise sum.
        """
        self._check_compatible(other, "superposition")
        left, right = np.asarray(self.vector), np.asarray(other.vector)
        if self.vector_type == "bipolar":
            summed = np.sign(left + right)
            combined = np.where(summed == 0, self._tie_signs(other), summed)
        elif self.vector_type == "binary":
            combined = np.bitwise_or(left, right)
        else:
            combined = left + right
        return self._derive(f"({self.symbol})+({other.symbol})", combined)

    def from_vector(self, vec: np.ndarray) -> "SymbolicVector":
        """Return a validated copy of this vector carrying ``vec`` (the instance itself is not mutated)."""
        return self._derive(self.symbol, np.asarray(vec))

    @staticmethod
    def cleanup(query: np.ndarray, memory: list) -> np.ndarray:
        """Return the vector in memory most similar to the query."""
        sims = [float(np.dot(query, v) / len(query)) for v in memory]
        return memory[int(np.argmax(sims))]


# Example utility function


def encode_symbol(symbol: str, dim: int = 512, vector_type: str = "bipolar") -> list:
    return SymbolicVector.from_symbol(symbol, dim, vector_type).vector


def similarity(vec1: np.ndarray, vec2: np.ndarray) -> float:
    return float(np.dot(vec1, vec2) / len(vec1))
