"""Small research-only binary logistic model; no data or split inference."""

import math
import statistics
from dataclasses import dataclass

PENALTY = .02
STEP = .25
MAX_ITERATIONS = 3000
GRADIENT_TOLERANCE = 1e-9
MAX_ROWS = 4096
MAX_ABS = 1e6


def _features(row, dimension):
    if (type(row) not in (tuple, list) or len(row) != dimension
            or any(type(x) not in (int, float) or not -MAX_ABS <= x <= MAX_ABS for x in row)):
        raise ValueError("invalid bounded numeric predictors")
    return tuple(float(x) for x in row)


def _scaled(row, center, scale):
    z = tuple((x - mu) / sd for x, mu, sd in zip(row, center, scale))
    if any(not math.isfinite(x) for x in z):
        raise ValueError("nonfinite standardized predictor")
    return (1.0, *z)


def _sigmoid(z):
    if not math.isfinite(z):
        raise ValueError("nonfinite logistic score")
    if z >= 0:
        return 1 / (1 + math.exp(-z))
    e = math.exp(z)
    return e / (1 + e)


@dataclass(frozen=True, slots=True)
class BinaryLogistic:
    center: tuple
    scale: tuple
    weights: tuple
    iterations: int

    def predict(self, row):
        row = _features(row, len(self.center))
        z = _scaled(row, self.center, self.scale)
        return _sigmoid(math.fsum(w*x for w, x in zip(self.weights, z)))


def fit_logistic(rows, outcomes):
    """Fit supplied research fold only; mean log loss + .02/2 times slopes squared."""
    if (type(rows) not in (tuple, list) or type(outcomes) not in (tuple, list)
            or not 2 <= len(rows) <= MAX_ROWS or len(outcomes) != len(rows)
            or any(type(y) is not int or y not in (0, 1) for y in outcomes)
            or len(set(outcomes)) != 2 or type(rows[0]) not in (tuple, list)
            or len(rows[0]) not in (1, 2)):
        raise ValueError("one or two predictors and mixed exact binary outcomes required")
    dimension = len(rows[0])
    raw = tuple(_features(row, dimension) for row in rows)
    cols = tuple(zip(*raw))
    center = tuple(math.fsum(col) / len(col) for col in cols)
    scale = tuple(statistics.pstdev(col) for col in cols)
    if any(not math.isfinite(s) or s <= 0 for s in scale):
        raise ValueError("constant or invalid predictor scale")
    data = tuple(_scaled(row, center, scale) for row in raw)
    weights = [0.0] * (dimension + 1)
    n = len(data)
    for iteration in range(1, MAX_ITERATIONS + 1):
        residual = [_sigmoid(math.fsum(w*x for w, x in zip(weights, row))) - y
                    for row, y in zip(data, outcomes)]
        gradient = [math.fsum(row[j] * err for row, err in zip(data, residual)) / n
                    + (PENALTY * weights[j] if j else 0.0) for j in range(len(weights))]
        if max(abs(g) for g in gradient) <= GRADIENT_TOLERANCE:
            return BinaryLogistic(center, scale, tuple(weights), iteration)
        weights = [w - STEP*g for w, g in zip(weights, gradient)]
    raise ValueError("logistic solver did not reach its fixed tolerance")
