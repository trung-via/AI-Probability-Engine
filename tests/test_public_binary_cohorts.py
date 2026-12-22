import json
import unittest
from copy import deepcopy

from ape.core import fingerprint
from ape.research_memory import summarize_public_binary_cohorts


# Exact public aggregate scores; no observations, per-row labels or predictions.
_FROZEN = json.loads("""
{
  "lagdelta": {
    "center": [
      0.011046511627906977
    ],
    "scale": [
      0.0861418390871685
    ],
    "weights": [
      -0.08782328806426853,
      0.7176281370780013
    ]
  },
  "lagdelta_spread": {
    "center": [
      0.011046511627906977,
      0.0819186046511628
    ],
    "scale": [
      0.0861418390871685,
      0.1783671121819561
    ],
    "weights": [
      -0.019886920579813956,
      0.36369651854618223,
      0.7734617372814885
    ]
  },
  "train_rate": 0.4806201550387597
}
""")
_COHORTS = json.loads("""
[
  {
    "source_sha256": "5d11311f5841582780520197ed15bc91830154e15b3bf65e89d3813ba6eb9891",
    "evidence_sha256": "c76ffa7cbe594ce5dfb7886a39b6409db775e5e43592a10b484b4f161659cc5e",
    "requested": [
      "2025-01-01",
      "2025-12-31"
    ],
    "observed": [
      "2025-01-06",
      "2025-12-29"
    ],
    "coverage": "COMPLETE_DECLARED",
    "n": 52,
    "events": 14,
    "scores": {
      "model": {
        "brier": 0.19298075184760582,
        "log_loss": 0.5714173254436195
      },
      "primary": {
        "brier": 0.23155632419412212,
        "log_loss": 0.6553953864103901
      },
      "constant": {
        "brier": 0.241431034562457,
        "log_loss": 0.6760008480638261
      }
    },
    "primary_intervals": {
      "brier_skill": [
        0.02319390103713215,
        0.32605504606375485
      ],
      "log_loss_difference": [
        -0.15360447556213985,
        -0.008228231805512503
      ]
    },
    "adverse_vs_primary": {
      "brier": 14,
      "log_loss": 14
    }
  },
  {
    "source_sha256": "00c746e42827575c593a1db83e0f4a72d115c577683cb53c85da1cdb807dab9f",
    "evidence_sha256": "0ac7dcaa6c792ae56917387dd2d5025487b6e12af7012613ace08ca9e7a5bfab",
    "requested": [
      "2026-01-01",
      "2026-11-30"
    ],
    "observed": [
      "2026-01-05",
      "2026-10-13"
    ],
    "coverage": "PARTIAL",
    "n": 41,
    "events": 20,
    "scores": {
      "model": {
        "brier": 0.2516883212403418,
        "log_loss": 0.6976599452491374
      },
      "primary": {
        "brier": 0.2573657790978176,
        "log_loss": 0.7076525336166769
      },
      "constant": {
        "brier": 0.24990289924532566,
        "log_loss": 0.6929530700174741
      }
    },
    "primary_intervals": {
      "brier_skill": [
        -0.05679564612218457,
        0.10060064610987984
      ],
      "log_loss_difference": [
        -0.05183986400226762,
        0.03319100613835743
      ]
    },
    "adverse_vs_primary": {
      "brier": 17,
      "log_loss": 17
    }
  }
]
""")


class PublicCohortTests(unittest.TestCase):
    def setUp(self):
        self.series = {
            "model_sha256": fingerprint(_FROZEN["lagdelta_spread"]),
            "primary_baseline_sha256": fingerprint(_FROZEN["lagdelta"]),
            "constant_baseline_sha256": fingerprint(_FROZEN["train_rate"]),
            "target_sha256": fingerprint("next 13-week auction discount rate strict increase"),
            "predictors_sha256": fingerprint("prior rate delta and prior 26-minus-13 spread"),
            "uncertainty_sha256": fingerprint("2000 circular moving blocks of 4, seed 20261228, 95% percentile"),
            "epsilon": 1e-12,
        }
        self.cohorts = [{**deepcopy(c), "series_sha256": fingerprint(self.series)} for c in _COHORTS]

    def test_actual_public_aggregate_comparison(self):
        output = summarize_public_binary_cohorts(self.series, self.cohorts)
        first, second = output["cohorts"]
        self.assertEqual((first["aggregate"]["n"], second["aggregate"]["n"]), (52, 41))
        self.assertAlmostEqual(first["vs_primary"]["brier_skill"], .16659260972797696)
        self.assertAlmostEqual(second["vs_primary"]["brier_skill"], .022059878657441745)
        self.assertLess(second["vs_constant_descriptive_only"]["brier_skill"], 0)
        self.assertEqual(second["aggregate"]["coverage"], "PARTIAL")
        self.assertEqual(second["aggregate"]["primary_intervals"], self.cohorts[1]["primary_intervals"])
        self.assertNotIn("interval", second["vs_constant_descriptive_only"])
        self.assertNotIn("status", output)
        self.assertNotIn("gate", output)
        self.assertEqual(first["cohort_sha256"], fingerprint(self.cohorts[0]))
        body = {k: v for k, v in output.items() if k != "summary_sha256"}
        self.assertEqual(output["summary_sha256"], fingerprint(body))
        self.cohorts[0]["scores"]["model"]["brier"] = 0.1
        self.assertNotEqual(first["aggregate"], self.cohorts[0])
        rekeyed = dict(reversed(list(self.series.items())))
        self.assertEqual(summarize_public_binary_cohorts(rekeyed, [first["aggregate"], second["aggregate"]]), output)

    def test_signed_zero_is_canonical_only_for_validated_cohort_scores(self):
        positive, negative = deepcopy(self.cohorts), deepcopy(self.cohorts)
        for cohorts, zero in ((positive, 0.0), (negative, -0.0)):
            row = cohorts[0]
            row["scores"]["model"] = {"brier": zero, "log_loss": zero}
            row["scores"]["primary"]["log_loss"] = zero
            row["primary_intervals"] = {"brier_skill": [zero, .5], "log_loss_difference": [zero, zero]}
        original_negative = json.dumps(negative, sort_keys=True)
        expected = summarize_public_binary_cohorts(self.series, positive)
        observed = summarize_public_binary_cohorts(self.series, negative)
        self.assertEqual(json.dumps(observed, sort_keys=True), json.dumps(expected, sort_keys=True))
        self.assertEqual(json.dumps(negative, sort_keys=True), original_negative)
        self.assertIn("-0.0", original_negative)
        self.assertNotIn("-0.0", json.dumps(observed["cohorts"][0], sort_keys=True))
        negative[0]["scores"]["model"]["brier"] = False
        with self.assertRaisesRegex(ValueError, "invalid score"):
            summarize_public_binary_cohorts(self.series, negative)

    def test_series_identity_including_both_baselines(self):
        for key in ("model_sha256", "primary_baseline_sha256", "constant_baseline_sha256",
                    "predictors_sha256", "target_sha256", "uncertainty_sha256"):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "mixed series"):
                summarize_public_binary_cohorts({**self.series, key: "a" * 64}, self.cohorts)

    def test_bad_or_missing_dates_and_coverage(self):
        for key, bad in (("observed", None), ("observed", ["2026-11-03", "2026-10-13"]),
                         ("observed", ["2026-01-05", "2026-12-13"]),
                         ("requested", ["20260101", "2026-11-30"]), ("coverage", None)):
            with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                summarize_public_binary_cohorts(self.series, [self.cohorts[0], {**self.cohorts[1], key: bad}])
        with self.assertRaisesRegex(ValueError, "overlapping"):
            summarize_public_binary_cohorts(self.series, self.cohorts[::-1])
        with self.assertRaisesRegex(ValueError, "overlapping"):
            summarize_public_binary_cohorts(self.series, [self.cohorts[0], {
                **self.cohorts[1], "requested": ["2025-12-31", "2026-11-30"]}])

    def test_bad_scores_counts_digests_and_intervals(self):
        tests = (("events", 53), ("n", True), ("evidence_sha256", "bad"),
                 ("source_sha256", "A" * 64), ("adverse_vs_primary", {"brier": -1, "log_loss": 0}),
                 ("primary_intervals", {"brier_skill": [.4, .3], "log_loss_difference": None}),
                 ("primary_intervals", {"brier_skill": [0, 2], "log_loss_difference": None}),
                 ("scores", {**self.cohorts[0]["scores"], "model": {"brier": float("nan"), "log_loss": .5}}),
                 ("scores", {**self.cohorts[0]["scores"], "model": {"brier": .2, "log_loss": 100}}))
        for key, bad in tests:
            with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                summarize_public_binary_cohorts(self.series, [{**self.cohorts[0], key: bad}])

    def test_zero_skill_and_no_invented_intervals(self):
        c = self.cohorts[0]
        c["scores"]["primary"]["brier"] = c["scores"]["constant"]["brier"] = 0.
        with self.assertRaisesRegex(ValueError, "undefined"):
            summarize_public_binary_cohorts(self.series, [c])
        c["primary_intervals"] = {"brier_skill": None, "log_loss_difference": None}
        result = summarize_public_binary_cohorts(self.series, [c])["cohorts"][0]
        self.assertIsNone(result["vs_primary"]["brier_skill"])
        self.assertIsNone(result["vs_constant_descriptive_only"]["brier_skill"])
        self.assertIsNone(result["aggregate"]["primary_intervals"]["log_loss_difference"])
