from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest

from ape.core import fingerprint
from ape.historical import issue, reconcile, write_once, summarize
from ape.prospective import verify_forecast_manifest


def fixture():
    start = datetime(2021, 1, 1, tzinfo=timezone.utc)
    def ts(i, hour=0):
        return (start + timedelta(days=i, hours=hour)).isoformat().replace("+00:00","Z")
    samples, records, labels = [], [], []
    for i in range(21):
        samples.append(dict(sample_id=f"d{i}", entity="A", origin=ts(i),
                            target_start=ts(i, 1), label_end=ts(i, 12),
                            label_available_at=ts(i, 14)))
        records.append(dict(revision=dict(entity="A", feature="x", event_at=ts(i, -1),
                              available_at=ts(i, -1), revision_id="v1"), value=float(i % 4)))
        labels.append(dict(target_id=f"d{i}", label=int(i%4 >= 2), available_at=ts(i,14)))
    config = dict(origin=ts(20), calibration_start=ts(14), horizon_seconds=43200,
                  spec=[dict(name="x",feature="x",operation="lag",offset=1)],
                  shared_entities=[], penalty=.02, epsilon=1e-9)
    provenance = dict(source_url="synthetic:fixture", license="authored fixture",
                      timezone="UTC", availability_basis="declared synthetic times",
                      target_definition="binary planted class")
    return dict(config=config, provenance=provenance, samples=samples, records=records,
                labels=labels), ts


class HistoricalTest(unittest.TestCase):
    def test_full_workflow_and_duplicate(self):
        data, ts = fixture()
        first = issue(**data)
        self.assertEqual(first,issue(**data))
        self.assertIsNotNone(first["model"]["logistic"])
        self.assertIsNotNone(first["model"]["calibration"])
        self.assertEqual(verify_forecast_manifest(first["manifest"])["targets"][0]["target_id"],"d20")
        r = reconcile(first,data["labels"],reconciled_at=ts(21))
        self.assertEqual(r["native_reconciliation"]["resolved_count"],1)
        self.assertEqual(r["evidence_lane"],"HISTORICAL_ONLY")
        self.assertEqual(summarize([r,r])["native_dashboard"]["paired_count"],1)
        with self.assertRaises(ValueError):
            summarize([r["native_reconciliation"]])
        changed=deepcopy(r); changed["evidence_lane"]="PROSPECTIVE"
        changed["historical_sha256"]=fingerprint({k:v for k,v in changed.items() if k!="historical_sha256"})
        with self.assertRaises(ValueError):
            summarize([changed])
        flip = deepcopy(data["labels"]); flip[-1]["label"] ^= 1
        conflict = reconcile(first,flip,reconciled_at=ts(21))
        with self.assertRaisesRegex(ValueError,"conflicting"):
            summarize([r,conflict])
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/"issue.json"
            self.assertEqual(write_once(p,first),write_once(p,first))
            with self.assertRaisesRegex(ValueError,"conflicting"):
                write_once(p,{"different":True})

    def test_future_values_labels_and_order_do_not_change_issue(self):
        data, ts = fixture()
        prior = issue(**data)
        data["records"].append(dict(revision=dict(entity="A",feature="x",
            event_at=ts(19,-1),available_at=ts(20,1),revision_id="v2"),value=999.))
        data["labels"][-1]["label"] ^= 1
        data["samples"][-1]["label_available_at"]=ts(22)
        data["labels"][-1]["available_at"]=ts(22)
        data["records"].reverse()
        data["samples"].reverse()
        data["labels"].reverse()
        self.assertEqual(prior,issue(**data))

    def test_delayed_training_label_purged_and_unknown_outcome(self):
        data, ts = fixture()
        data["samples"][13]["label_available_at"]=ts(14)
        data["labels"][13]["available_at"]=ts(14)
        result=issue(**data)
        self.assertNotIn("d13",result["source"]["fit_labels"])
        unknown=reconcile(result,data["labels"],reconciled_at=ts(20,13))
        self.assertEqual(unknown["native_reconciliation"]["unknown_count"],1)
        self.assertIsNone(unknown["native_reconciliation"]["receipt"]["scores"])
        self.assertEqual(unknown,reconcile(result,[],reconciled_at=ts(20,13)))
        with self.assertRaisesRegex(ValueError,"conflicting"):
            summarize([unknown,reconcile(result,data["labels"],reconciled_at=ts(21))])

    def test_bad_provenance_horizon_and_availability(self):
        data,ts=fixture()
        invalid=deepcopy(data)
        invalid["provenance"]["license"]=""
        with self.assertRaises(ValueError):
            issue(**invalid)
        invalid=deepcopy(data)
        invalid["config"]["horizon_seconds"]=100
        with self.assertRaises(ValueError):
            issue(**invalid)
        invalid=deepcopy(data)
        invalid["labels"][0]["available_at"]=ts(0,15)
        with self.assertRaises(ValueError):
            issue(**invalid)
        first=issue(**data)
        invalid=deepcopy(data["labels"])
        invalid[-1]["available_at"]=ts(20,2)
        with self.assertRaises(ValueError):
            reconcile(first,invalid,reconciled_at=ts(21))

    def test_no_training_labels_abstain(self):
        data,ts=fixture()
        data["labels"]=[r for r in data["labels"] if int(r["target_id"][1:])>=14]
        result=issue(**data)
        self.assertIsNone(result["manifest"])
        self.assertIsNone(result["model"]["baseline"])
        self.assertIn("NO_ADMITTED_TRAIN_LABEL", {r["reason"] for r in result["excluded"]})

    def test_missing_feature_abstain(self):
        data,ts=fixture()
        # Distinct entity lacks features. No imputation or score for it.
        data["samples"][-1]["entity"]="B"
        r=issue(**data)
        self.assertIsNone(r["manifest"])
        self.assertEqual(r["forecast_target_count"],0)
        self.assertEqual(r["excluded"][-1]["reason"],"FEATURE_UNAVAILABLE")
        with self.assertRaises(ValueError):
            reconcile(r,data["labels"],reconciled_at=ts(21))


if __name__=="__main__":
    unittest.main()
