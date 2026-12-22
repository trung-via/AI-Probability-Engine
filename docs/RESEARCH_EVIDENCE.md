# APE-01 | Research evidence and integration decisions
Review date: 2026-12-16. Evidence is documentation/literature, not installed benchmarks.
| ID | Evidence | What APE adopts | Constraint / falsification | Planned proof |
|---|---|---|---|---|
| R01 | [RD-Agent quantitative model workflow](https://github.com/microsoft/RD-Agent/blob/main/docs/scens/model_agent_fin.rst) | hypothesis → implementation → evaluation → feedback | adaptive search can overfit; no access to blind feedback during tuning | 3 controlled research rounds, all attempts recorded |
| R02 | [Qlib docs](https://github.com/microsoft/qlib/blob/main/docs/index.rst), [data layer](https://github.com/microsoft/qlib/blob/main/docs/component/data.rst) | data handlers, model workflow, backtest adapter | China-market examples do not prove Vietnam-market compatibility; point-in-time data needed | verify dates, adjustments, universe, cost and naive comparator on a frozen fixture |
| R03 | [PySR examples](https://github.com/astroautomata/PySR/blob/master/docs/src/examples.md), [Julia backend](https://github.com/astroautomata/PySR/blob/master/docs/src/backend.md) | complexity-aware equation search, constrained operator set | symbolic model may be spuriously complex; Julia compatibility unresolved | recover planted relation on out-of-sample points; null false positives bounded |
| R04 | [Hyndman rolling-origin evaluation](https://otexts.com/fpp3/tscv.html) | chronological rolling evaluation with horizon-specific labels | multi-step overlapping labels cause dependence; purge boundaries | timestamp adversarial fixtures |
| R05 | [Gneiting & Raftery 2007](https://doi.org/10.1198/016214506000001437) | proper probabilistic loss, score distributions rather than point accuracy | no single score proves calibration alone | analytic scoring fixtures and simulation |
| R06 | [scikit-learn calibration](https://scikit-learn.org/stable/modules/calibration.html) | reliability curves, disjoint calibrator fit | default random CV inappropriate for time series | outer-time test; independent calibration windows |
| R07 | [Deflated Sharpe Ratio](https://papers.ssrn.com/sol3/papers.cfm?abstract_id=2460551) | selection trial count and non-normality awareness | DSR is not proof of return or forecast skill | simulate strategy costs, audit all trials |
| R08 | [Chronos](https://github.com/amazon-science/chronos-forecasting), [TimesFM](https://github.com/google-research/timesfm) | quantile forecast challengers | training-data overlap and quantile crossing; CPU/memory unknown | pinned model IDs, untouched prospective test, monotonic quantiles |
| R09 | [GIFT-Eval](https://github.com/SalesforceAIResearch/gift-eval) | forecasting benchmark protocol | public data may overlap pretrained models | pin subset, compare same horizon and loss; label retrospective |
| R10 | [Vnstock](https://github.com/vnstock-official/vnstock), [Vietlott](https://vietlott.vn/) | candidate real-data adapters | provider access, licensing, quality and timestamps not verified | sample fixtures and provenance audit before use |
## Decisions
- RD-Agent: learn orchestration; do not import full runtime into MVP.
- Qlib/PySR: optional, adapter-first; compatibility spike before implementation.
- Baselines first: historical class frequency (train only), persistence, seasonal naive, logistic regression; for lottery uniform subset distribution; no deep learning until benchmark shows a gap.
- Monte Carlo: generate null and alternative distributions rather than invent predictive probabilities. For 6/45: 8,145,060 equally likely sets, marginal 6/45 under fair independent draws; six selections within a draw dependent. Test aggregate marginal Brier separately from joint distribution quality.
- Equity labels: total-return close-to-close over h sessions, cutoff after close and availability; zero threshold for binary UP vs NOT_UP; any three-class threshold specified before fitting. Separate executable strategy from forecast label.
- General reference: SciPy/statsmodels, PyMC, StatsForecast, MAPIE, MLflow evaluated later only when required.
## Open questions
Exact dependency matrix Windows/Python, live data rights and historical availability, prospective sample size, hardware benchmark, benchmark contamination. No empirical claims or package versions pinned yet. Gate APE-01 operational skill proficiency remains pending; paper protocol and draft skill library are provided.

## Foundation-First actual evidence update (22 December 2026 ICT)
The preceding evidence matrix and open questions are the 16 December historical snapshot. [Owner-approved APE-FF-20261222-01](https://github.com/trung-via/AI-Probability-Engine/issues/13#issuecomment-7945374088) sets prospective execution priorities, and [the authenticated FF-01/02 receipt](https://github.com/trung-via/AI-Probability-Engine/issues/13#issuecomment-7945767346) records the following distinct evidence categories.

| Slice | Actual evidence | Decision / limit |
|---|---|---|
| FF-01 PySR | [PySR v2.7.3](https://github.com/astroautomata/PySR/tree/a686ee0583b0891fb317dc741d014a26bfc4f9d9) and [SymbolicRegression.jl v2.7.2](https://github.com/astroautomata/SymbolicRegression.jl/tree/53d0dd2c6138ffed6208cffbe8396149d22320ac) upstream source/version/license inspected (Apache-2.0); Julia/PySR/juliacall not installed on the inspected Windows interpreter, available RAM 2.52 GiB. No cold installation or invocation within resource cap. | Temporary dependency/resource HOLD, not algorithm rejection. Resume only with verified compatible isolated runtime and material capacity change. |
| FF-02 distribution comparator | Actual Python 3.14.7 / NumPy 2.5.2 / [SciPy 1.18.0](https://github.com/scipy/scipy/tree/54ef5423f2e4376230ec3bfda6912a07a50958e3) (BSD core), OLS and bounded Student-t MLE, 8 forecast arms across two fresh synthetic cases; 993 train / 593 calibration / 693 held rows each. Heavy-tail pinball AR-Gaussian 0.224360 → Student-t 0.222999 (+0.606%, paired 14-index 2,000-rep CI −0.269% to +1.447%, MDE 1%); Gaussian control −0.015%. Peak observed RSS ~96 MiB, no additional packages. | RETAIN_BASE_STOP; actual mature algorithm execution with adverse evidence, not sufficient superiority or G05/G08 PASS. Two synthetic seeds are exploratory only. |
| F03 scoring | Common stdlib quantile metrics validate finite monotonic predictions, score equal-weight quantile pinball, observed fractions and outer-interval coverage/width/nominal mass. No calibration/CRPS/gate claim. | Shared evaluator, not an engine or dependency; preserve binary scoring and formal validation paths. |

FF-02 private frozen artifacts and hashes are referenced in the receipt; no synthetic/public result changes G04 custody or promotes a scientific gate.
