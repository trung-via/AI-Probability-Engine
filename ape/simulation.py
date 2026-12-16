"""Seeded, bounded synthetic fixtures; no live prediction or trading."""
import random

from .mathematics import MAX_POPULATION, _finite, _integer, _probability

MAX_SAMPLES = 100_000
MAX_SUBSET_ITEMS = 1_000_000
MAX_SEED = (1 << 64) - 1


def _rng(seed):
    return random.Random(_integer(seed, "seed", 0, MAX_SEED))


def _count(count):
    return _integer(count, "count", 1, MAX_SAMPLES)


def uniform_subset_draws(n, k, count, *, seed):
    """Independent uniform k-subsets of range(n), sorted, no replacement within a draw."""
    _integer(n, "n", 1, MAX_POPULATION)
    _integer(k, "k", 0, n)
    _count(count)
    if count * k > MAX_SUBSET_ITEMS:
        raise ValueError("subset output exceeds item budget")
    rng = _rng(seed)
    return tuple(tuple(sorted(rng.sample(range(n), k))) for _ in range(count))


def bernoulli_draws(probability, count, *, seed):
    """IID binary draws, null probability supplied explicitly."""
    p = _probability(probability)
    _count(count)
    rng = _rng(seed)
    return tuple(int(rng.random() < p) for _ in range(count))


def gaussian_noise(count, *, seed, sigma=1.0):
    """IID centered Gaussian noise or exact zero when sigma=0."""
    _count(count)
    sigma = _finite(sigma, "sigma")
    if sigma < 0:
        raise ValueError("sigma must be nonnegative")
    rng = _rng(seed)
    return tuple(_finite(rng.gauss(0.0, sigma), "noise") for _ in range(count))


def planted_linear(count, *, seed, slope, intercept, sigma=0.0):
    """Independent x~U[-1,1], y=slope*x+intercept+N(0,sigma^2)."""
    _count(count)
    slope = _finite(slope, "slope")
    intercept = _finite(intercept, "intercept")
    sigma = _finite(sigma, "sigma")
    if sigma < 0:
        raise ValueError("sigma must be nonnegative")
    rng = _rng(seed)
    rows = []
    for _ in range(count):
        x = rng.uniform(-1.0, 1.0)
        y = _finite(slope * x + intercept + rng.gauss(0.0, sigma), "planted response")
        rows.append((x, y))
    return tuple(rows)
