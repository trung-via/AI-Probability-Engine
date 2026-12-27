"""Separate V2 historical CLI. No writes to legacy or prospective paths."""
import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ape.core import parse_json, fingerprint
from ape.forecast_contract import verify_prediction
from ape.historical import write_once
from ape.model_registry import registry
from ape.walk_forward import run, synthetic_fixture, reconcile_issued, summarize_pairs


def load(path):
    return parse_json(Path(path).read_text(encoding="utf-8"))


def verify_report(report):
    body = {k: v for k,v in report.items() if k != "run_sha256"}
    if (report.get("version") != "APE.HistoricalWalkForward.v2"
            or report.get("evidence_lane") != "HISTORICAL_ONLY"
            or report.get("formal_gate_advanced") is not False
            or fingerprint(body) != report.get("run_sha256")):
        raise ValueError("historical V2 report digest/lane mismatch")
    for issuance in report["issuances"]:
        if fingerprint({k:v for k,v in issuance.items() if k!="issuance_sha256"}) != issuance["issuance_sha256"]:
            raise ValueError("issuance digest mismatch")
        for wrapper in issuance["forecasts"]:
            verify_prediction(wrapper["prediction"])
    if report.get("protocol_sha256") != fingerprint(report["protocol"]):
        raise ValueError("protocol digest mismatch")
    revisions = {}
    for pair in report["paired_rows"]:
        tid = pair["target_id"]
        rev = None
        if pair["revision_id"] is not None:
            rev = {"target_id":tid,"revision_id":pair["revision_id"],
                   "available_at":pair["label_available_at"],"label":pair["outcome"]}
        if tid in revisions and revisions[tid] != rev:
            raise ValueError("conflicting paired outcome")
        revisions[tid] = rev
    rmap = {k:[v] for k,v in revisions.items() if v is not None}
    for issuance in report["issuances"]:
        for row in issuance["forecasts"]:
            if row["prediction"]["protocol_sha256"] != report["protocol_sha256"]:
                raise ValueError("prediction protocol mismatch")
        if issuance["source"]["provenance"] != report["protocol"]["provenance"]:
            raise ValueError("source provenance mismatch")
    pairs = reconcile_issued(report["issuances"],rmap,reconciled_at=report["reconciled_at"],
                             verify_fit_catalog=False,
                             declared_candidates=report["protocol"]["config"]["candidates"])
    if pairs != report["paired_rows"] or summarize_pairs(pairs,report["protocol"]["config"]["candidates"]) != report["comparison_groups"]:
        raise ValueError("historical V2 pair/summary mismatch")
    ids = {i["source"]["target"]["target_id"] for i in report["issuances"]}
    skipped = report["skipped_target_ids"]
    if len(ids) != report["issued_target_count"] or len(skipped) != len(set(skipped)) or ids.intersection(skipped) or len(ids)+len(skipped) != report["target_count"]:
        raise ValueError("historical V2 coverage mismatch")
    return report["run_sha256"]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="action",required=True)
    p=sub.add_parser("run");p.add_argument("input");p.add_argument("output")
    p=sub.add_parser("demo");p.add_argument("output")
    p=sub.add_parser("catalog");p.add_argument("output")
    p=sub.add_parser("verify");p.add_argument("report")
    args=parser.parse_args()
    if args.action=="verify":
        print(verify_report(load(args.report)))
        return
    value=registry() if args.action=="catalog" else run(synthetic_fixture() if args.action=="demo" else load(args.input))
    print(write_once(args.output,value))


if __name__=="__main__":
    main()
