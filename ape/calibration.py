"""Fixed-width binary calibration on the designated calibration fold only."""
from dataclasses import dataclass

from .core import fingerprint
from .mathematics import _integer, _probability, binary_brier, binary_log_loss
from .validation import Split, _indexed


def _rows(split, observations):
    if type(split) is not Split:
        raise ValueError("validated Split required")
    observations = tuple(observations)
    ids = tuple(s.sample_id for s in split.calibration)
    p = _indexed(((i, p) for i, p, _ in observations), ids, labels=False)
    y = _indexed(((i, y) for i, _, y in observations), ids, labels=True)
    return tuple((i, v, target) for (i, v), (_, target) in zip(p, y))


def _bin(p, bins):
    return min(int(p * bins), bins - 1)


@dataclass(frozen=True, slots=True)
class BinaryCalibrator:
    split_digest: str
    fit_digest: str
    bin_counts: tuple
    bin_positive_counts: tuple
    bin_rates: tuple

    def predict(self, probability):
        return self.bin_rates[_bin(_probability(probability), len(self.bin_rates))]


def fit_calibrator(split, observations, *, bins=10):
    """Fit on all and only calibration IDs.

    Beta(1,1) smoothing for occupied bins and global smoothed rate for empty
    bins. No automatic tuning, uncertainty bounds or holdout inputs.
    """
    _integer(bins, "bins", 1, 100)
    rows = _rows(split, observations)
    counts, positives = [0] * bins, [0] * bins
    for _, p, y in rows:
        b = _bin(p, bins)
        counts[b] += 1
        positives[b] += y
    fallback = (sum(positives) + 1) / (len(rows) + 2)
    rates = tuple((y + 1) / (n + 2) if n else fallback for n, y in zip(counts, positives))
    return BinaryCalibrator(split.digest, fingerprint(rows), tuple(counts), tuple(positives), rates)


def calibration_diagnostics(split, observations, model, *, epsilon):
    """In-sample calibration diagnostics; NOT out-of-sample evidence."""
    rows = _rows(split, observations)
    if type(model) is not BinaryCalibrator or model.split_digest != split.digest or model.fit_digest != fingerprint(rows):
        raise ValueError("calibration fingerprint mismatch")
    if model != fit_calibrator(split, rows, bins=len(model.bin_rates)):
        raise ValueError("calibration model mismatch")
    predicted = [p for _, p, _ in rows]
    outcomes = [y for _, _, y in rows]
    fitted = [model.predict(p) for p in predicted]
    return {"count": len(rows), "raw_brier": binary_brier(predicted, outcomes),
            "calibrated_brier": binary_brier(fitted, outcomes),
            "raw_log_loss": binary_log_loss(predicted, outcomes, epsilon=epsilon),
            "calibrated_log_loss": binary_log_loss(fitted, outcomes, epsilon=epsilon),
            "bin_counts": model.bin_counts, "bin_positive_counts": model.bin_positive_counts,
            "bin_rates": model.bin_rates, "in_sample": True}
