"""Read-only V3 capability matrix; no optional package imports or installs."""
from importlib.metadata import PackageNotFoundError, version
from .forecast_contract import REPRESENTATIONS
from .model_registry import registry as v2_registry, RUNNABLE
from .algorithm_candidates_v3 import V3_CANDIDATES

TEST="python -m unittest discover -s tests -p test_algorithm_v3.py -v"
COMMAND="python tools/run_algorithm_v3.py demo NEW-report.json"

DETAILS={
 "beta_binomial":(["count"],"Declared fixed N=max_count; positive fixed concentration; smoothed pooled mean","O(rows+N)"),
 "dirichlet_multinomial":(["multiclass"],"Complete explicit fixed-total composition class mapping <=256 classes; Dirichlet(1) posterior","O(rows*dimension+classes*(trials+dimension))"),
 "seasonal_empirical":(list(REPRESENTATIONS),"Exact UTC period phase history; no nearest/lag substitution","O(rows+empirical fit)"),
 "seasonal_naive_quantile":(["quantile"],"Exact admitted seasonal lag and empirical lag residual pairs; no nearest-row substitution","O(rows+residual quantiles)"),
 "exponential_smoothing":(["binary","multiclass","count"],"Calendar-time exponential weights plus unit prior; decay and period fixed","O(rows+support)"),
 "poisson_bounded":(["count"],"Declared finite count support; conditional PMF with plug-in moment, not unbounded","O(rows+K)"),
 "nb_bounded":(["count"],"Declared finite count support; positive empirical overdispersion; conditional NB plug-in","O(rows+K)"),
 "hurdle_poisson_bounded":(["count"],"Declared finite count support; positive history; smoothed zero hurdle","O(rows+K)"),
 "gaussian_quantiles":(["quantile"],"At least two finite admitted labels; sample scale; no parameter CI","O(rows+levels)"),
 "count_mixture":(["count"],"Declared bounded count law; fixed equal empirical/conditional-Poisson weights","O(rows+K)"),
}


def inventory():
    old=v2_registry()
    entries=[dict(e,origin="V2",consumer="existing V2; V3 via explicit bridge" if e["id"] in RUNNABLE else "not a V3 model")
             for e in old["entries"]]
    for name in V3_CANDIDATES:
        kinds,conditions,cost=DETAILS[name]
        entries.append({"id":name,"kind":"COMPLETE_MODEL","status":"RUNNABLE_V3","target_kinds":kinds,
                        "conditions":conditions,"cost":cost+"; one fit attempt per target; <=10000 admitted train rows",
                        "fallback":"empirical or ABSTAIN if baseline unavailable",
                        "entrypoint":"ape.algorithm_candidates_v3.fit_v3",
                        "reproduce":COMMAND,"test":TEST,"evidence":"P121-125 synthetic technical fixture only",
                        "origin":"V3","consumer":"tools/run_algorithm_v3.py"})
    return {"version":"APE.AlgorithmRegistry.v3","p91_receipt":"8111757529",
            "v2_registry_version":old["version"],"formal_gate_advanced":False,"entries":entries}


def dependencies():
    # Metadata/version presence only: never import, benchmark or install these
    # libraries as part of Foundation. Upstream documentation checked Dec 27.
    raw=[
      ("scikit-learn","BSD-3-Clause","https://github.com/scikit-learn/scikit-learn/blob/main/COPYING",
       "https://scikit-learn.org/stable/install.html","64-bit Windows packages documented; NumPy/SciPy binary wheel stack",
       "CPU; cap jobs/BLAS threads, RAM by row/feature limits","https://scikit-learn.org/stable/common_pitfalls.html",
       "Fixed random_state; record versions, thread count, split; HGB/logistic bridge later"),
      ("statsmodels","BSD-3-Clause","https://www.statsmodels.org/stable/",
       "https://www.statsmodels.org/stable/install.html","Windows binaries documented; actual interpreter/wheel compatibility untested",
       "CPU; cap nobs, lag/model order and optimizer iterations","https://www.statsmodels.org/stable/",
       "Pin exact package/solver data and fit convergence; AR/ETS/state-space later"),
      ("xgboost","Apache-2.0","https://github.com/dmlc/xgboost/blob/master/LICENSE",
       "https://xgboost.readthedocs.io/en/stable/install.html","Windows binaries documented; VC runtime; CPU variant available",
       "CPU variant first; cap nthread, rounds, depth and histogram size","https://xgboost.readthedocs.io/en/stable/parameter.html",
       "Fixed seed, CPU, version, threads and objective; compare reproducibility locally"),
      ("lightgbm","MIT","https://github.com/lightgbm-org/LightGBM/blob/main/LICENSE",
       "https://lightgbm.readthedocs.io/en/stable/Installation-Guide.html","Windows binary/build routes documented; native OpenMP/runtime verify",
       "CPU; cap num_threads, leaves, iterations and max_bin","https://lightgbm.readthedocs.io/en/stable/Parameters.html",
       "CPU deterministic=true, force row/column mode, pinned binary; cross-platform equivalence unproven"),
      ("catboost","Apache-2.0","https://github.com/catboost/catboost/blob/master/LICENSE",
       "https://catboost.ai/docs/en/concepts/python-installation","64-bit Windows Python supported; bundled GPU support not needed",
       "CPU; cap thread_count, iterations/depth and RAM","https://catboost.ai/docs/en/references/training-parameters/performance",
       "Fixed seed and CPU mode, pinned binary; chronological categorical encoding required"),
      ("sktime","BSD-3-Clause","https://github.com/sktime/sktime/blob/main/LICENSE",
       "https://github.com/sktime/sktime/blob/main/pyproject.toml","Windows classifiers and 64-bit Python listed; soft dependencies vary by estimator",
       "CPU; bound lag/window/model and optional deps per estimator","https://github.com/sktime/sktime/",
       "Pin adapter, estimator and transitive package versions; test chronological cutoffs")
    ]
    rows=[]
    for name,lic,lic_url,install,windows,resources,reference,repro in raw:
        try:installed=version(name)
        except PackageNotFoundError:installed=None
        rows.append({"id":name,"license":lic,"license_source":lic_url,"install_source":install,
                     "windows_documentation":windows,"local_distribution_metadata_version":installed,
                     "resource_plan_not_measurement":resources,"reproducibility_source":reference,
                     "reproducibility_plan_not_tested":repro,"status":"DOCUMENTATION_ONLY_NOT_EXECUTED",
                     "adapter_entrypoint":None,"version_pin":None,"runtime_benchmark":None})
    return {"version":"APE.AlgorithmDependencyMatrix.v3","checked_date":"2026-12-27",
            "dependency_installation_performed":False,"rows":rows}


def backlog():
    pending=[
      ("seasonal_naive_extended","Seasonal naive residual uncertainty outside scalar quantile","Independent fixed-cadence distribution fixture; no nearest-row substitution"),
      ("hierarchical_eb","Multi-entity shrinkage/partial pooling","Define group/units/priors; independent held entity/time transfer"),
      ("ar_ets_state_space","AR, ETS, Kalman","Verified statsmodels/sktime adapter or bounded native with coherent predictive uncertainty"),
      ("markov_regime","Markov and change-state forecast","Separate state identification and score; causal delay and adverse drift"),
      ("unbounded_counts","Poisson/NB/zero-inflated count laws","V2 bounded support cannot express unbounded exact law; no truncation alias"),
      ("student_t","Student-t quantiles","Stable inverse CDF and validated tail controls; do not alias Gaussian"),
      ("ml_optional","Sklearn/HGB, XGBoost, LightGBM, CatBoost","Scoped dependency attestation, wheels, resource measurements, causal common benchmark"),
      ("variable_total_composition","Variable N and unconditional joint law","Distinct N uncertainty, no conditional score as joint"),
      ("decision_risk","Cost-sensitive decision layer","Separate predeclared utility and proper probabilities; lane B owns decision experiments"),
      ("zero_inflated","Separate structural-zero and sampling-zero latent mixture","Identifiable likelihood or explicit sensitivity; hurdle not ZIP"),
    ]
    return {"version":"APE.AlgorithmIntegrationBacklog.v3","entries":[{"id":i,"scope":s,"next_evidence":e,
             "status":"NOT_INTEGRATED","entrypoint":None} for i,s,e in pending]}
