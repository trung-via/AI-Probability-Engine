# APE-05 exploratory formula and clock-signal controls

Run `python -m tools.g05_exploratory_formula` in the repository root.
No inputs, writes, network or hidden labels. No change to G05 acceptance.

## Fixed v1 protocol

Master seed 20261223, 200 independent seeded whole-search repetitions per
condition. Four independent fair binary features per row. The clock index
is absolute: research uses 0–127, evaluation immediately follows at 128–255.
Separate seeded streams generate rows in each partition. Null labels are
independent fair bits. Alternatives agree with XOR(0,1) or the direct
period-8 shift-1 square wave with probability 0.80 independently at each row
conditional on the features and clock.

The search examines all 24 fixed rules: six pairwise XORs with both
polarities, and three square-wave periods (4, 8, 16), each with shifts 0
and 1 and both polarities. A wave votes 1 when
`(index + shift) % period < period // 2`, before polarity inversion. The
catalog has no identical functions over the joint bit and clock support
(exhaustively tested); two rules may still coincide on a finite sample.
Different wave rules can be correlated, so a non-target discovery under
an alternative can carry genuine proxy signal: it is wrong attribution,
not necessarily a false positive. Correct identification is the planted
catalog entry only. No search outside this finite vocabulary is implied.

Rank by minimum research Brier (equivalently maximum agreements at
fixed forecasts 0.4/0.6), with ties broken by first catalog entry. Evaluate
only the locked rule once; do not reset the clock, reselect or refit.
The 0.5 baseline scores on the same evaluation rows. A discovery requires
the original exploratory one-sided exact binomial tail at most 0.05 and
observed relative Brier improvement of at least 0.01. Under the stated null
the evaluation labels are fair and independent conditional on locked
predictions, including deterministic periodic predictions. This tail is
not a generic time-series significance test; correlated observations,
unknown period and adaptive out-of-sample selection need other controls.

Retain all research counts, the selected index and all evaluation evidence
per repetition, with 95% Wilson intervals across reruns for any discovery
and, for both plants, exact detection and non-target discovery separately.
This does not certify symbolic regression, calibration, or forecasting.
Keep formal G05 WAIT pending G04 and independent, preregistered confirmation
under the unchanged acceptance policy.
