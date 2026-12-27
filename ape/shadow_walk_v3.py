"""Bridge actual synthetic historical V2/V3 model outputs to offline shadow fixtures.

No live forecast creation, timestamp service, ledger, scheduler, or admission to
the native exploratory dashboard. External expected run/config SHA pins required.
"""
from .core import fingerprint, canonical_json
from .forecast_contract import digest, verify_prediction
from .algorithm_candidates_v3 import V3_CANDIDATES, VERSION as V3_MODEL
from .algorithm_walk_v3 import VERSION as V3_RUN
from .walk_forward import VERSION as V2_RUN, _verify_model, _verify_source
from .model_registry import BASELINE, VERSION as V2_MODEL
from .prospective import seal_forecast_manifest
from .shadow_prospective_v3 import freeze_shadow, compare_shadows, MODE

_FIXTURE_PROVENANCE = {"source_url":"synthetic:ape-v2-fixture",
                      "license":"original deterministic fixture","timezone":"UTC",
                      "availability_basis":"synthetic declared observation releases"}

def _take(run, pin, config_pin, engine, candidate, target_id):
    digest(pin); digest(config_pin)
    version = V3_RUN if engine == "V3" else V2_RUN
    if (type(run) is not dict or run.get("version") != version
            or run.get("run_sha256") != pin
            or fingerprint({k:v for k,v in run.items() if k!="run_sha256"}) != pin
            or run.get("evidence_lane") != "HISTORICAL_ONLY"
            or run.get("formal_gate_advanced") is not False):
        raise ValueError("wrong pinned synthetic run")
    protocol=run["protocol"]
    if (protocol.get("provenance") != _FIXTURE_PROVENANCE
            or fingerprint(protocol) != run["protocol_sha256"]
            or fingerprint(protocol["config"]) != config_pin
            or candidate not in protocol["config"]["candidates"]):
        raise ValueError("synthetic provenance or config mismatch")
    if engine=="V3" and candidate not in V3_CANDIDATES:
        raise ValueError("legacy candidate is not native V3")
    found=[i for i in run["issuances"] if i["source"]["target"]["target_id"]==target_id]
    if len(found)!=1: raise ValueError("unique target issuance required")
    i=found[0]; source=i["source"]
    if (fingerprint({k:v for k,v in i.items() if k!="issuance_sha256"})!=i["issuance_sha256"]
            or fingerprint(source)!=i["source_sha256"]
            or source["provenance"]!=_FIXTURE_PROVENANCE):
        raise ValueError("issuance or source integrity mismatch")
    available=_verify_source(source,{},verify_fit_catalog=False)
    models={}
    for w in i["forecasts"]:
        p=verify_prediction(w["prediction"])
        if (p["source_sha256"]!=i["source_sha256"] or p["target"]!=source["target"]
                or p["protocol_sha256"]!=run["protocol_sha256"]
                or p["available_at"]!=available or p["candidate_id"] in models):
            raise ValueError("prediction source or protocol mismatch")
        _verify_model(w,p,source);models[p["candidate_id"]]=p
    if set(models)!={BASELINE,*protocol["config"]["candidates"]}:
        raise ValueError("incomplete forecast roster")
    base,p=models[BASELINE],models[candidate]
    if (base["state"]!="PREDICT" or p["state"]!="PREDICT"
            or p["model_id"]!=candidate or p["model_version"]!=(V3_MODEL if engine=="V3" else V2_MODEL)):
        raise ValueError("actual fitted native arm required; no fallback attribution")
    if base["target"]["spec"]["kind"]!="binary":
        raise ValueError("bounded binary shadow fixture only")
    return i,base,p

def freeze_pair(v2,v3,*,v2_sha256,v3_sha256,v2_config_sha256,v3_config_sha256,
                v2_candidate,v3_candidate,target_id,simulated_observed_at):
    """One shared synthetic origin, two actual fitted model identities."""
    a,ab,ap=_take(v2,v2_sha256,v2_config_sha256,"V2",v2_candidate,target_id)
    b,bb,bp=_take(v3,v3_sha256,v3_config_sha256,"V3",v3_candidate,target_id)
    if (a["source_sha256"]!=b["source_sha256"] or ab["model_sha256"]!=bb["model_sha256"]
            or ab["distribution"]!=bb["distribution"]
            or v2["snapshot_sha256"]!=v3["snapshot_sha256"]
            or ap["model_sha256"]==bp["model_sha256"]):
        raise ValueError("common actual source and baseline, distinct models required")
    common={"mode":MODE,"v2_run_sha256":v2_sha256,"v3_run_sha256":v3_sha256,
            "v2_config_sha256":v2_config_sha256,"v3_config_sha256":v3_config_sha256,
            "v2_issuance_sha256":a["issuance_sha256"],"v3_issuance_sha256":b["issuance_sha256"],
            "target_id":target_id,"v2_prediction_sha256":ap["prediction_sha256"],
            "v3_prediction_sha256":bp["prediction_sha256"]}
    ph=fingerprint(common); t=ap["target"]
    def manifest(p,cfg):
        return seal_forecast_manifest({"kind":"binary","epsilon":1e-6,
            "cutoff":t["origin"],"issued_at":t["origin"],"protocol_sha256":ph,
            "model_sha256":p["model_sha256"],"baseline_sha256":ab["model_sha256"],
            "code_sha256":p["code_sha256"],"config_sha256":cfg,
            "source_sha256":a["source_sha256"],"formal_gate_advanced":False,
            "targets":[{"target_id":target_id,"target_start":t["target_start"],"target_end":t["target_end"],
                        "baseline":ab["distribution"]["p"],"candidate":p["distribution"]["p"]}]})
    body={**common,"v2":freeze_shadow("V2",manifest(ap,v2_config_sha256),simulated_observed_at=simulated_observed_at),
          "v3":freeze_shadow("V3",manifest(bp,v3_config_sha256),simulated_observed_at=simulated_observed_at)}
    return {**body,"bridge_sha256":fingerprint(body)}

def assess_pair(bridge,*,expected_sha256,as_of,observations):
    digest(expected_sha256)
    if (bridge.get("bridge_sha256")!=expected_sha256 or bridge.get("mode")!=MODE
            or fingerprint({k:v for k,v in bridge.items() if k!="bridge_sha256"})!=expected_sha256):
        raise ValueError("bridge differs from frozen original")
    return compare_shadows(bridge["v2"],bridge["v3"],
        v2_sha256=bridge["v2"]["shadow_sha256"],v3_sha256=bridge["v3"]["shadow_sha256"],
        as_of=as_of,observations=observations)
