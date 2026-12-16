# APE-00 | Charter 0.1
**Mission:** discover whether data contains reproducible predictive signal; estimate calibrated probabilities; document uncertainty and counterevidence.
**Human:** Trung. **Brain:** Mark (research and decision). **Engineering:** scoped implementation. **Validator:** separate execution context and access to blind data; cannot be the same role that tuned the candidate. Role separation is a design requirement, not yet deployed.
**Scope:** synthetic controls, fair/biased lottery research (Mega 6/45 first), Vietnam stocks 1/5-session forecasts. General time series benchmark. Sports, credit risk and other labs deferred.
**Non-goals:** guaranteed predictions, picking winning lottery tickets, real-money trading, leverage, replacing professional advice, uncontrolled self-modification. No predictive advantage is a valid research result.
**Architecture:** one Python project, local-first Windows production target; CPU-first, optional adapters, immutable research evidence. Use minimal packages initially. Financial and lottery decisions remain outside the engine.
**Success:** reproduce an experiment, resist null data, recover planted signal, forecast prospectively without leakage, compare to strong baselines and report calibrated uncertainty. A deployed pipeline may correctly return NO_PREDICTIVE_EDGE.
**Change policy:** version all experiment specs, gates, contracts and model releases. Alter thresholds only prospectively with documented rationale; never reclassify old experiments after seeing results.
