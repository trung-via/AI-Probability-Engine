# V3 native algorithms (P121–125, historical research only)

Owner dispatch: [APE-PHASE121-150-20261227-01](https://github.com/trung-via/AI-Probability-Engine/issues/13#issuecomment-8114434557).
This optional path preserves V1/V2, the frozen Phase21 scorer, science gates,
prospective configuration and all existing schedules. No third-party import,
install, remote fit, trade, source acquisition or live issuance is involved.
Synthetic tests establish technical scope, not predictive advantage.

## Reproduce
Use new output paths (the native write-once helper rejects changed contents).
```console
python tools/run_algorithm_v3.py registry algorithm_registry_v3.json
python tools/run_algorithm_v3.py dependencies algorithm_dependency_matrix.json
python tools/run_algorithm_v3.py backlog algorithm_integration_backlog.json
python tools/run_algorithm_v3.py fixture new-input.json
python tools/run_algorithm_v3.py demo new-demo.json
python tools/run_algorithm_v3.py run new-input.json new-repeat.json
python -m unittest discover -s tests -p test_algorithm_v3.py -v
```
The registry inherits 4 runnable V2 candidates (including baseline), 1 V1
entrypoint, 17 source-verified primitives and 6 documented references from
the actual P91 registry and appends 10 runnable V3 model families. A parameter
variant does not count as a distinct algorithm. Inventory exports are
generated, not another registry service. Dependency output reports only
local distribution metadata (if present), official documentation, license and
resource/reproducibility **plans**; all optional runtimes remain unexecuted.

Input extends the historical V2 dataset JSON by one required
`algorithm_options` object. Its exact fields are period_seconds (positive
integer UTC seconds), decay (strictly between zero and one), beta_concentration
(positive fixed prior concentration), fixed_trial_definitions (list of exact
target definitions for count of successes out of fixed N=max_count),
bounded_count_definitions (exact target definitions whose observed count
domain is 0..K), and composition_rules (map from exact definition to components,
trials and classes: mapping of class names to nonnegative integer count
vectors). Each composition lists all distinct nonnegative integer vectors
of that length with exactly the fixed total; <=256 classes. The target must
declare the corresponding complete categorical support (class order is the
V2 spec order). No variable-total composition, no pretending marginal or
conditional scores are unconditional joint scores. The target support
represents a declared domain, not a truncation or silent clip of observed
outcomes. Count outside support is refused by V2 dataset validation. Fixed
trial and bounded count declarations are disjoint. Configuration candidate
roster is explicitly selected, not dynamically loaded.

## Runnable families
| Candidate | Actual method | Limits and adverse cases |
|---|---|---|
| beta_binomial | Beta-binomial predictive PMF; pooled smoothed train proportion and predeclared concentration | fixed N, concentration not learned; misspecified dispersion possible |
| dirichlet_multinomial | Dirichlet(1) updated by complete training composition component totals; exact joint composition posterior predictive as categorical PMF | fixed N and common probability parameter; no separate hierarchical group or unseen total |
| seasonal_empirical | Existing native empirical model on exactly phase-matched admitted UTC history | no time-slot borrowing; not naive point forecast; fallback if no matched phase |
| seasonal_naive_quantile | Exactly one previous-season admitted label as location plus empirical past exact-lag residual quantiles | no missing lag fill, needs admitted anchor and residual pairs |
| exponential_smoothing | Calendar-age exponential weights and unit pseudocount on binary, multiclass or bounded-count labels | seed/prior matters; nonconstant gaps use actual elapsed time, fallback on all-weight underflow |
| poisson_bounded | Moment plug-in Poisson normalized over declared bounded support | not unbounded Poisson or estimated truncated MLE; zero mean degeneracy |
| nb_bounded | Method-of-moments NB size from train mean/variance, PMF conditional on domain | overdispersion only; not unbounded NB or truncated MLE; failure falls back |
| hurdle_poisson_bounded | Smoothed zero probability and positive conditional Poisson PMF from positive moments | distinct from zero-inflated mixture; no positive train labels -> fallback |
| gaussian_quantiles | Train mean, sample SD and standard-normal quantiles | asymmetry/tails not established; degenerate constant permitted |
| count_mixture | Fixed 1/2 bounded Poisson + 1/2 add-one historical empirical PMFs | no adaptive selection or optimization against held outcomes |

Baseline and the three existing V2 candidates call the actual existing
`fit_candidate`. All V3 arms call the one bounded `fit_v3` dispatcher. Explicit
source partitions are guarded with V2 _verify_source and actual supplied
revision catalog at their cutoff; candidate fit receives only admitted train
and development rows. V3 arms use only train; inherited development_recent
uses the identical V2 frozen development fit selection. Each new arm uses one
fit attempt, <=10000 source rows (raw origins also bounded by V2), count support
<=4096, complete composition <=256. Native grid fits remain bounded by
max_fit_attempts. Runtime and output capacity are bounded by the V2 50,000
prediction limit. Unsupported model/domain, insufficient history or failed
numeric fit has actual reason and attempt count, exact baseline fallback or
abstention if no baseline. A valid extremely small concentration can make
derived Beta parameters underflow/subnormal: the fitted arm records explicit
unrepresentable concentration and falls back. PMF normalization rejects
nonfinite log masses and positive probabilities rounded to zero rather than
confusing them with structural zero mass. Hurdle post-normalization scaling
and final mixtures check the same invariant, with a sum-first equal mixture
to preserve representable subnormal mass; direct composition helpers reject
short/malformed parameter vectors and incomplete support. Model envelope pins fitted target IDs and row,
distribution, protocol, source and code hashes. V3 does not accept externally
supplied issuance reports; CLI produces a same-input deterministic report,
not a digital signature or independent time authority.

Pairing is a separate post-issuance stage with one row per declared arm on
every unique issued target (including fallback, abstention, unresolved
outcomes or unavailable score). Existing V2 score and summary functions
compare candidate and baseline using exact same target representation and
outcome revision. Zero mass at an observed bounded count leads to explicit
nonfinite/unavailable loss, never epsilon clipping; coverage counts and
common matched intersection are reported and no automatic ranking occurs.
No pooling unlike metrics. No independent-row interval or live benefit
claim. Scientific acceptance still requires a fresh predeclared domain,
adequate independent information, power, dependence-aware uncertainty,
reproducibility and applicable custody.

## P125 dependency disposition
Sources and resource rationale are exact URLs in generated matrix. Prioritize
statsmodels for later AR/ETS/state-space and sklearn for optional causal
tabular comparators; boosting adapters only after native controls and
justified new cohort. Sktime offers broader estimator composition with
optional dependencies, so audit per estimator, not blanket install.
Documented Windows packages are not proof of this laptop's Python ABI or
actual runtime readiness. Exact pinned binaries/transitives, CPU limits,
memory/runtime measurements, deterministic repeat and causal adapter tests
remain prerequisites. No new package requirements or service. The
backlog retains hierarchical pooling, unbounded count and zero-inflated
laws, marked state, Student-t and risk decisions instead of claiming those
have been executed. Hurdle is not zero-inflation; V2 bounded count is not an
unbounded law. Distribution modeling and cost-sensitive decision policy
remain separate (Lane B provides decision research).
