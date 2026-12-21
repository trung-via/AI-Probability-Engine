# Bounded exploratory binary logistic baseline

`ape.logistic.fit_logistic(rows, outcomes)` fits one or two numeric
predictors and returns an immutable model with `predict(row)`. Supply
only preselected research-fold predictors and exact 0/1 outcomes. The
caller defines dates, availability, targets, and held scoring. This
module performs no classification-threshold choice, data access, split
inference, probability calibration, forecasting service or deployment.

The model standardizes using research population means and standard
deviations only. It minimizes mean binary log loss plus 0.02/2 times
squared slopes, with unpenalized intercept. From zero coefficients,
deterministic full-batch gradient steps of 0.25 stop at an infinity
gradient tolerance of 1e-9 within 3,000 iterations or reject. There is
no optimizer hyperparameter search. For standardized research columns
and intercept the likelihood Hessian spectral norm is bounded above by
one quarter of the number of coefficients (using its trace); the fixed
slope penalty only adds 0.02 to this bound. Zero-variance columns, invalid
or single-class labels, malformed rows and nonfinite calculations reject.

Probability evaluation uses APE's proper Brier and clipped natural-log
loss downstream. The exploratory historical UCI Bike Sharing benchmark
uses strictly past lag counts, train-only event threshold and transforms,
and a reused public retrospective evaluation, not an independently
validated, prospective forecast. No gate update or runtime claim.
