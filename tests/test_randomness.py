"""Deterministic, small source tests for exploratory randomness diagnostics."""
from fractions import Fraction
import itertools
import unittest

from ape.randomness import (consecutive_overlap_test, marginal_frequency_test,
                            subset_randomness_battery)
from ape.simulation import uniform_subset_draws


def _draws(n, k, m, seed):
    return tuple(tuple(x+1 for x in row)
                 for row in uniform_subset_draws(n, k, m, seed=seed))


class RandomnessTests(unittest.TestCase):
    def test_analytic_frequency(self):
        r = marginal_frequency_test([(1,2), (2,3)], n=4, k=2)
        self.assertEqual(r["counts"], (1,2,1,0))
        self.assertEqual(r["expected_count"], 1)
        self.assertEqual(r["pearson"], 2)
        self.assertEqual(r["dependence_correction"], 1.5)
        self.assertEqual(r["corrected_pearson"], 3)
        self.assertEqual(r["asymptotic_df"], 3)

    def test_exact_null_mean_by_enumeration(self):
        subsets = tuple(itertools.combinations(range(1,5),2))
        results = [marginal_frequency_test(rows,n=4,k=2)["corrected_pearson"]
                   for rows in itertools.product(subsets,repeat=2)]
        self.assertEqual(sum(results)/len(results),3)

    def test_mega_correction_and_unordered(self):
        rows = _draws(45,6,12,8)
        r = marginal_frequency_test(rows,n=45,k=6)
        self.assertEqual(r["dependence_correction"],44/39)
        self.assertEqual(r,marginal_frequency_test(
            [tuple(reversed(row)) for row in rows], n=45,k=6))

    def test_overlap_support_exact_pmf_and_moments(self):
        rows = [(1,2,3), (2,3,4), (1,2,3)]
        r = consecutive_overlap_test(rows,n=4,k=3)
        self.assertEqual(r["null_pmf"],(Fraction(0),Fraction(0),
                                       Fraction(3,4),Fraction(1,4)))
        self.assertEqual(r["counts"],(0,0,2,0))
        self.assertEqual(r["observed_mean"],2)
        self.assertEqual(r["null_mean"],2.25)
        self.assertEqual(r["null_variance"],.1875)
        self.assertLess(r["standardized_mean"],0)
        self.assertEqual(r["grouped_pearson"],0)
        self.assertFalse(r["informative"])

    def test_grouping_is_null_only_and_conserves_mass(self):
        histories = [_draws(45,6,100,3), [(1,2,3,4,5,6)]*100]
        a,b = [consecutive_overlap_test(rows,n=45,k=6) for rows in histories]
        project = lambda r: tuple((g["lo"],g["hi"],g["expected"]) for g in r["groups"])
        self.assertEqual(project(a),project(b))
        self.assertGreater(len(a["groups"]),1)
        self.assertEqual(sum(g["observed"] for g in a["groups"]),99)
        self.assertAlmostEqual(sum(g["expected"] for g in a["groups"]),99)
        self.assertTrue(all(g["expected"]>=5 for g in a["groups"]))
        self.assertGreater(b["standardized_mean"],0)
        self.assertGreater(b["grouped_pearson"],a["grouped_pearson"])

    def test_mc_deterministic_ties_and_holm(self):
        rows = _draws(45,6,100,42)
        a = subset_randomness_battery(rows,n=45,k=6,replicates=35,seed=321)
        b = subset_randomness_battery(rows,n=45,k=6,replicates=35,seed=321)
        c = subset_randomness_battery(rows,n=45,k=6,replicates=35,seed=322)
        self.assertEqual(a,b)
        self.assertNotEqual(a["exceedances"],c["exceedances"])
        self.assertEqual(a["family"],("marginal_frequency","consecutive_overlap"))
        self.assertEqual(a["p_values"],tuple((x+1)/36 for x in a["exceedances"]))
        self.assertEqual(a["evidence_type"],"EXPLORATORY_RANDOMNESS_DIAGNOSTIC")
        self.assertFalse(a["formal_gate_advanced"])
        # Both feasible histories tied on the single group (not a test alert).
        tiny = subset_randomness_battery([(1,), (2,)], n=2,k=1,
                                        replicates=9,seed=7)
        self.assertEqual(tiny["p_values"],(1,1))
        self.assertEqual(tiny["reject"],(False,False))

    def test_strong_bias_and_sticky_witness(self):
        rows = [(1,2,3,4,5,6)]*100
        r = subset_randomness_battery(rows,n=45,k=6,replicates=99,seed=42)
        self.assertEqual(r["p_values"],(.01,.01))
        self.assertEqual(r["adjusted_p_values"],(.02,.02))
        self.assertEqual(r["reject"],(True,True))

    def test_invalid_draws_every_entrypoint(self):
        cases = ([], [(1,2)], [(1,1),(2,3)], [(1,), (2,3)],
                 [(1,5),(2,3)], [(0,2),(2,3)], [(True,2),(2,3)],
                 [(1.0,2),(2,3)], ["12",(2,3)], [None,(2,3)],
                 frozenset(((1,2),(2,3))), {1:(1,2),2:(2,3)})
        for func in (marginal_frequency_test,consecutive_overlap_test,
                     lambda x,**kw: subset_randomness_battery(
                         x,replicates=1,seed=1,**kw)):
            for x in cases:
                with self.subTest(func=func,x=x):
                    with self.assertRaises(ValueError):
                        func(x,n=4,k=2)
            for n,k in ((True,1),(4,False),(4,2.0),(1,1),(1001,1),(4,4),(4,0)):
                with self.assertRaises(ValueError):
                    func([(1,2),(2,3)],n=n,k=k)

    def test_bounds_seed_replicate_and_work(self):
        rows = [(1,2),(2,3)]
        for seed,reps in ((True,1),(-1,1),(2**64,1),(1,True),(1,0),(1,10001)):
            with self.assertRaises(ValueError):
                subset_randomness_battery(rows,n=4,k=2,replicates=reps,seed=seed)
        with self.assertRaises(ValueError):
            subset_randomness_battery([tuple(range(1,1000))]*3,n=1000,k=999,
                                      replicates=10000,seed=0)

    def test_general_upper_bound_large_k(self):
        rows = [tuple(range(1,1000)),tuple(range(2,1001))]
        r = subset_randomness_battery(rows,n=1000,k=999,replicates=2,seed=1)
        self.assertEqual(r["marginal_frequency"]["dependence_correction"],999)
        self.assertEqual(r["consecutive_overlap"]["counts"][998],1)
        self.assertEqual(r["consecutive_overlap"]["null_pmf"][998],Fraction(999,1000))
        self.assertEqual(r["p_values"][1],1)

class RandomnessChunkTests(unittest.TestCase):
    def test_single_and_contiguous_stream_exact_original(self):
        from ape.randomness import subset_randomness_chunk, combine_randomness_chunks
        for n, k, rows in ((2, 1, [(1,), (2,)]),
                           (45, 6, _draws(45, 6, 40, 17)),
                           (45, 6, [(1,2,3,4,5,6)]*40)):
            expected = subset_randomness_battery(rows, n=n, k=k, replicates=35, seed=73)
            single = subset_randomness_chunk(rows, n=n, k=k, replicates=35, seed=73)
            self.assertEqual(combine_randomness_chunks([single]), expected)
            pieces = [subset_randomness_chunk(rows, n=n, k=k, replicates=r,
                        seed=seed, stream_seed=73, stream_offset=offset)
                      for r, seed, offset in ((7, 101, 0),(9, 102, 7),(19, 103, 16))]
            self.assertEqual(combine_randomness_chunks(pieces), expected)
            self.assertEqual(combine_randomness_chunks(reversed(pieces)), expected)
            self.assertIs(type(single["frequency_score"]), Fraction)
            self.assertIs(type(single["overlap_score"]), Fraction)
        # Exact ties: one overlap group and two marginal histories.
        self.assertEqual(combine_randomness_chunks([
            subset_randomness_chunk([(1,), (2,)], n=2, k=1,
                                    replicates=3, seed=1),
            subset_randomness_chunk([(1,), (2,)], n=2, k=1,
                                    replicates=4, seed=2)])["p_values"], (1, 1))

    def test_independent_streams_plus_one_and_schema(self):
        from ape.randomness import subset_randomness_chunk, combine_randomness_chunks
        from ape.mathematics import holm_bonferroni
        rows = _draws(45, 6, 50, 29)
        chunks = [subset_randomness_chunk(rows, n=45, k=6, replicates=r, seed=s)
                  for r, s in ((5, 12), (13, 23))]
        expected_parts = [subset_randomness_battery(rows, n=45, k=6,
                          replicates=r, seed=s) for r, s in ((5, 12), (13, 23))]
        result = combine_randomness_chunks(chunks)
        exc = tuple(sum(p["exceedances"][i] for p in expected_parts) for i in range(2))
        p = tuple((e+1)/19 for e in exc)
        self.assertEqual(set(result), set(expected_parts[0]))
        self.assertEqual(result["seed"], (12, 23))
        self.assertEqual(result["replicates"], 18)
        self.assertEqual(result["exceedances"], exc)
        self.assertEqual(result["p_values"], p)
        for key, value in holm_bonferroni(p).items():
            self.assertEqual(result[key], value)
        for key in ("marginal_frequency", "consecutive_overlap",
                    "formal_gate_advanced", "family", "null"):
            self.assertEqual(result[key], expected_parts[0][key])

    def test_budget_opt_in_does_not_weaken_existing(self):
        from unittest.mock import patch
        from ape.randomness import subset_randomness_chunk, combine_randomness_chunks
        rows = _draws(45, 6, 100, 42)
        expected = subset_randomness_battery(rows, n=45, k=6, replicates=20, seed=1)
        with patch("ape.randomness.MAX_MC_WORK", 6450):
            with self.assertRaises(ValueError):
                subset_randomness_battery(rows, n=45, k=6, replicates=20, seed=1)
            with self.assertRaises(ValueError):
                subset_randomness_chunk(rows, n=45, k=6, replicates=20, seed=1)
            self.assertEqual(combine_randomness_chunks([
                subset_randomness_chunk(rows, n=45, k=6, replicates=10,
                                        seed=1, stream_seed=1),
                subset_randomness_chunk(rows, n=45, k=6, replicates=10,
                                        seed=2, stream_seed=1, stream_offset=10)]),
                expected)

    def test_digest_and_invalid_combination(self):
        from ape.randomness import (MAX_CHUNKS, subset_randomness_chunk,
                                    combine_randomness_chunks)
        rows = [(1, 2), (2, 3), (3, 4)]
        get = lambda rows=rows, **kw: subset_randomness_chunk(rows, **{
                             "n": 4, "k": 2, "replicates": 4, "seed": 5} | kw)
        first = get()
        within = get([tuple(reversed(row)) for row in rows], seed=6)
        self.assertEqual(first["draws_sha256"], within["draws_sha256"])
        self.assertEqual(combine_randomness_chunks([first, within])["replicates"], 8)
        reversed_history = get(list(reversed(rows)), seed=6)
        self.assertNotEqual(first["draws_sha256"], reversed_history["draws_sha256"])
        for pieces in ([], itertools.repeat(first, MAX_CHUNKS+1),
                       [first, first], [first, reversed_history],
                       [first, get(seed=6, n=5)],
                       [first, get([(1,), (2,), (3,)], k=1, seed=6)],
                       [first, get(seed=6, stream_seed=5, stream_offset=3)],
                       [first, get(seed=6, stream_seed=5, stream_offset=5)],
                       [first, {**within, "exceedances": (5, 0)}],
                       [first, {**within, "frequency_score": Fraction(999)}],
                       [first, {**within, "draws_sha256": "bad"}],
                       [first, {**within, "replicates": 10000}],
                       [first, {**within, "seed": True}],
                       [first, {**within, "n": 5}]):
            with self.subTest(pieces=str(pieces)[:100]):
                with self.assertRaises(ValueError):
                    combine_randomness_chunks(pieces)
        with self.assertRaises(ValueError):
            get(stream_offset=1)
        with self.assertRaises(ValueError):
            get(stream_seed=8, stream_offset=10000)


if __name__ == "__main__":
    unittest.main()
