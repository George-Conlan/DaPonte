"""The monte_carlo tolerance method (spec 6.8): sample the sources, evaluate the full model.

Each sample sets every tolerance source to one value drawn from its band, then evaluates the
target constant (and only what it depends on) with the ordinary evaluator, so nonlinear
effects that the linearized methods miss are included. The claim this supports is narrow, as
the spec says: an empirical distribution for the sampled cases, reported with its sample count,
seed and distribution so anyone can reproduce it exactly.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from .diagnostics import DaPonteError

DISTRIBUTIONS = ("uniform", "normal")


@dataclass
class Stats:
    samples: int
    seed: int
    distribution: str
    values: list[float] = field(default_factory=list)  # SI values of the successful samples
    failed: int = 0
    first_error: str = ""  # "CODE: message" of the first failed sample

    @property
    def mean(self) -> float:
        return sum(self.values) / len(self.values)

    @property
    def std(self) -> float:
        if len(self.values) < 2:
            return 0.0
        m = self.mean
        return math.sqrt(sum((v - m) ** 2 for v in self.values) / (len(self.values) - 1))

    def describe(self) -> str:
        how = f"{self.samples} samples, seed {self.seed}, {self.distribution}"
        if self.distribution == "normal":
            how += " with ±3σ = the band, clipped to it"
        return how


def make_sampler(rng: random.Random, distribution: str):
    """A function giving each source one deviation per sample (memoized, so a source used
    in several places takes the same value everywhere in that sample)."""
    drawn: dict[str, float] = {}

    def sampler(label: str, minus: float, plus: float) -> float:
        if label not in drawn:
            if distribution == "uniform":
                d = rng.uniform(-minus, plus)
            else:
                mid, sigma = (plus - minus) / 2, (plus + minus) / 6
                d = min(plus, max(-minus, rng.gauss(mid, sigma)))
            drawn[label] = d
        return drawn[label]

    return sampler


def run(checker, sym, samples: int, seed: int = 1, distribution: str = "uniform") -> tuple[list, list[str]]:
    """Evaluate `sym` once per sample. Returns (values, errors): values[i] is the value of sample i,
    or None when that sample failed to evaluate; errors lists "CODE: message" per failure."""
    from .evaluator import DependencyFailed, Evaluator

    if distribution not in DISTRIBUTIONS:
        raise ValueError(f"distribution must be one of {', '.join(DISTRIBUTIONS)}")
    if samples < 1:
        raise ValueError("monte_carlo needs at least one sample")
    rng = random.Random(seed)
    values, errors = [], []
    for _ in range(samples):
        ev = Evaluator(checker)
        ev.sampler = make_sampler(rng, distribution)
        try:
            values.append(ev.const(sym))
        except DaPonteError as err:
            values.append(None)
            errors.append(f"{err.diagnostic.code}: {err.diagnostic.message}")
        except DependencyFailed as dep:
            values.append(None)
            d = ev.failed.get(dep.sym)
            errors.append(f"{d.code}: {d.message}" if d is not None else f"{dep.sym.qualified} failed")
    return values, errors


def stats(nums: list[float | None], seed: int, distribution: str, errors: list[str]) -> Stats:
    s = Stats(len(nums), seed, distribution)
    s.values = [x for x in nums if x is not None]
    s.failed = len(nums) - len(s.values)
    s.first_error = errors[0] if errors else ""
    return s
