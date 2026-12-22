"""Small research-only binary logistic model; no data or split inference."""

import math
import statistics
from dataclasses import dataclass

PENALTY = .02
MAX_ITERATIONS = 64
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


def _penalty(value):
    if type(value) not in (int, float) or not 1e-6 <= value <= 1e3:
        raise ValueError("penalty must be between 1e-6 and 1000")
    return float(value)


def _logistic_state(data, outcomes, weights, penalty, offsets=None):
    losses, residuals, curvatures = [], [], []
    for i, (row, y) in enumerate(zip(data, outcomes)):
        terms = (w * x for w, x in zip(weights, row))
        score = math.fsum(terms if offsets is None else (*terms, offsets[i]))
        p, q = _sigmoid(score), _sigmoid(-score)
        margin = -score if y else score
        losses.append(max(margin, 0.) + math.log1p(math.exp(-abs(margin))))
        residuals.append(-q if y else p)
        curvatures.append(p * q)
    n = len(data)
    objective = math.fsum(losses) / n + penalty * math.fsum(w*w for w in weights[1:]) / 2
    gradient = tuple(math.fsum(row[j] * err for row, err in zip(data, residuals)) / n
                     + (penalty * weights[j] if j else 0.)
                     for j in range(len(weights)))
    return objective, gradient, curvatures


def _newton_direction(data, curvature, gradient, penalty):
    """Factor the SPD Hessian in-place and solve H step = gradient."""
    d, n = len(gradient), len(data)
    factor = [[0.] * d for _ in range(d)]
    for i in range(d):
        for j in range(i + 1):
            h = math.fsum(row[i] * row[j] * a for row, a in zip(data, curvature)) / n
            if i == j and i:
                h += penalty
            v = h - math.fsum(factor[i][k] * factor[j][k] for k in range(j))
            if i == j:
                if not math.isfinite(v) or v <= 0:
                    raise ValueError("logistic Hessian is not positive definite")
                factor[i][j] = math.sqrt(v)
            else:
                factor[i][j] = v / factor[j][j]

    forward = [0.] * d
    for i in range(d):
        forward[i] = (gradient[i] - math.fsum(factor[i][k] * forward[k] for k in range(i))) / factor[i][i]
    step = [0.] * d
    for i in range(d - 1, -1, -1):
        step[i] = (forward[i] - math.fsum(factor[k][i] * step[k] for k in range(i + 1, d))) / factor[i][i]
    return step


def _fit_logistic_weights(data, outcomes, penalty, *, offsets=None):
    weights = (0.,) * len(data[0])
    if offsets is not None:
        successes = sum(outcomes)
        failures = len(outcomes) - successes
        # Place an observed offset near the empirical logit. Starting at
        # zero can saturate all fixed offsets and yield a huge Newton step.
        empirical = math.log(successes) - math.log(failures)
        weights = (empirical - sorted(offsets)[failures],)
    state = _logistic_state(data, outcomes, weights, penalty, offsets)
    for iteration in range(1, MAX_ITERATIONS + 1):
        objective, gradient, curvature = state
        norm = max(map(abs, gradient))
        if norm <= GRADIENT_TOLERANCE:
            return weights, iteration
        step = _newton_direction(data, curvature, gradient, penalty)
        slope = math.fsum(g * v for g, v in zip(gradient, step))
        if not math.isfinite(slope) or slope <= 0:
            raise ValueError("invalid logistic Newton direction")
        for backtrack in range(40):
            fraction = math.ldexp(1., -backtrack)
            trial = tuple(w - fraction * v for w, v in zip(weights, step))
            trial_state = _logistic_state(data, outcomes, trial, penalty, offsets)
            trial_objective, trial_gradient, _ = trial_state
            predicted = fraction * slope
            # Near the optimum the objective difference can be below one
            # ulp; then require a strict gradient improvement instead.
            if ((trial_objective < objective and trial_objective <= objective - 1e-4 * predicted)
                    or (predicted <= 4 * math.ulp(objective)
                        and trial_objective <= objective + 2 * math.ulp(objective)
                        and max(map(abs, trial_gradient)) < norm)):
                weights, state = trial, trial_state
                break
        else:
            raise ValueError("logistic backtracking did not improve the objective")
    raise ValueError("logistic solver did not reach its fixed tolerance")


def fit_logistic(rows, outcomes, *, penalty=PENALTY):
    """Fit a bounded research fold: mean log loss + penalty/2 times slopes squared.

    Predictors are standardized on this fold only. Newton/IRLS uses an
    unpenalized intercept, deterministic Cholesky solves and backtracking.
    """
    penalty = _penalty(penalty)
    if (type(rows) not in (tuple, list) or type(outcomes) not in (tuple, list)
            or not 2 <= len(rows) <= MAX_ROWS or len(outcomes) != len(rows)
            or any(type(y) is not int or y not in (0, 1) for y in outcomes)
            or len(set(outcomes)) != 2 or type(rows[0]) not in (tuple, list)
            or not 1 <= len(rows[0]) <= 32):
        raise ValueError("one to 32 predictors and mixed exact binary outcomes required")
    dimension = len(rows[0])
    raw = tuple(_features(row, dimension) for row in rows)
    cols = tuple(zip(*raw))
    center = tuple(math.fsum(col) / len(col) for col in cols)
    scale = tuple(statistics.pstdev(col) for col in cols)
    if any(not math.isfinite(s) or s <= 0 for s in scale):
        raise ValueError("constant or invalid predictor scale")
    data = tuple(_scaled(row, center, scale) for row in raw)
    weights, iterations = _fit_logistic_weights(data, outcomes, penalty)
    return BinaryLogistic(center, scale, weights, iterations)
