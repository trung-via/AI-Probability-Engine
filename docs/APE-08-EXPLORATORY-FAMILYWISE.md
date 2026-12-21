# G08 optional familywise arithmetic discovery

Explicit opt-in only: `tools.g08_arithmetic_familywise.discover(research_rows, held_rows)`.
The original `tools.g08_arithmetic_search.discover` and CLI remain unchanged. This
returns exploratory numeric MSE, not event probabilities or predictive approval.
Caller data provenance is unverified. It does not establish chronology, custody,
or confirmation; G08 remains WAIT.

Use the original mean baseline, ten ordered bases, fitted safe expressions,
and research ranking (relative MSE plus 0.01 per additional node, then catalog
order). Apply two-sided single-slope OLS tests to all ten slots using Holm at
0.05, then require observed raw research R² ≥ 0.05. Invalid, duplicate, or
unfittable slots have p=1; constant labels produce ten explicit unfit slots and
only the baseline. The returned p-value is the conditional Gaussian-null tail
`I_(1−R²)((n−2)/2, 1/2)`, evaluated numerically (3–256 research rows).
Under the complete null with independent Gaussian errors of common variance
and constant mean conditional on the fixed predictors, this is a familywise
procedure. It does not guarantee strong control for false basis identification
under misspecified alternatives, or validity under dependent/heteroskedastic
errors, non-Gaussian noise, adaptive catalogs, or repeated use of a holdout.
At n=256, R²=0.05 already gives p≈0.000311, smaller than Holm's strictest
0.005 threshold. The practical cutoff dominates there; the study does not
isolate a benefit of Holm itself. This cutoff is an observed research effect,
not a confidence bound on the true effect.

Candidate identity is frozen before examining held rows. Score only the chosen
candidate plus the same baseline once. No fallback or refit when a held
expression fails or loses. No selection leaves the candidate score absent.

## Prior exploratory benchmark (not rerun for this module)

Protocol `APE-G08-PUBLIC-FWER-V1`, master seed 20261231, v1 base
`fb7b5bb18e675709dbe5a60438136a7ccaf19945`, v1 source blob
`6391429f0231d6b8c0ce56ff5a1536c32472d4ee`, original JSON audit SHA-256
`854682fcb7870eff1d85ec2ea14766444a73e42121b6197ddd3a92f8a29758ac`.
Paired 256 research / 64 held rows; 200 replicates per null, strong interaction,
and weak interaction condition. Neither profile selected on null (0/200 each);
both correctly selected with a held gain on strong (200/200 each). Weak
correct + held gain: 1/200 original vs 115/200 optional, +57 percentage points
(paired 95% percentile interval: +50.5 to +64.0). Weak matched policy MSE
2.40793 vs 2.31473. The optional policy also worsened held MSE relative to
the common mean baseline in 29/200 weak runs (original: 0/200).
Zero-based weak replicate IDs: 10, 14, 15, 31, 45, 54, 59, 68, 75, 76, 79,
84, 90, 96, 97, 112, 123, 126, 130, 136, 157, 158, 163, 164, 166, 171,
174, 178, 194. There was one wrong weak structure and no invalid held
evaluation in that study. Results refer to those public synthetic conditions
only. Do not reuse them as independent scientific confirmation.
