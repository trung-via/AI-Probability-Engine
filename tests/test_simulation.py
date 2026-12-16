import random
import unittest

from ape.simulation import uniform_subset_draws, bernoulli_draws, gaussian_noise, planted_linear


class SimulationTests(unittest.TestCase):
    def test_uniform_subsets_exact_pilot(self):
        draws = uniform_subset_draws(45, 6, 10000, seed=123)
        counts = [0] * 7
        for draw in draws:
            self.assertEqual(len(draw), 6)
            self.assertEqual(tuple(sorted(set(draw))), draw)
            self.assertTrue(all(0 <= v < 45 for v in draw))
            counts[len(set(range(6)).intersection(draw))] += 1
        self.assertEqual(counts, [3931, 4262, 1567, 229, 11, 0, 0])

    def test_subset_degeneracy(self):
        self.assertEqual(uniform_subset_draws(3, 0, 2, seed=0), ((), ()))
        self.assertEqual(uniform_subset_draws(3, 3, 2, seed=0), ((0, 1, 2),) * 2)

    def test_seed_reproducibility_and_isolation(self):
        functions = (
            lambda seed: uniform_subset_draws(10, 3, 20, seed=seed),
            lambda seed: bernoulli_draws(.4, 50, seed=seed),
            lambda seed: gaussian_noise(20, seed=seed),
            lambda seed: planted_linear(20, seed=seed, slope=2, intercept=1, sigma=.1),
        )
        state = random.getstate()
        for fn in functions:
            self.assertEqual(fn(42), fn(42))
            self.assertNotEqual(fn(42), fn(43))
        self.assertEqual(state, random.getstate())

    def test_bernoulli_endpoints(self):
        self.assertEqual(bernoulli_draws(0, 4, seed=1), (0,) * 4)
        self.assertEqual(bernoulli_draws(1, 4, seed=1), (1,) * 4)

    def test_planted_relation(self):
        rows = planted_linear(20, seed=19, slope=3, intercept=-2)
        for x, y in rows:
            self.assertTrue(-1 <= x <= 1)
            self.assertEqual(y, 3 * x - 2)
        self.assertEqual(gaussian_noise(20, seed=19, sigma=0), (0.0,) * 20)
        noisy = planted_linear(20, seed=19, slope=3, intercept=-2, sigma=.2)
        self.assertNotEqual(noisy, rows)
        self.assertEqual(tuple(x for x, y in noisy), tuple(x for x, y in rows))

    def test_invalid_inputs_and_resource_budget(self):
        calls = [
            lambda: uniform_subset_draws(True, 1, 1, seed=0),
            lambda: uniform_subset_draws(1, 2, 1, seed=0),
            lambda: uniform_subset_draws(10001, 1, 1, seed=0),
            lambda: uniform_subset_draws(1000, 1000, 1001, seed=0),
            lambda: uniform_subset_draws(10, 3, 100001, seed=0),
            lambda: bernoulli_draws(True, 1, seed=0),
            lambda: bernoulli_draws(-.1, 1, seed=0),
            lambda: bernoulli_draws(.5, 0, seed=0),
            lambda: bernoulli_draws(.5, 1, seed=True),
            lambda: gaussian_noise(1, seed=-1),
            lambda: gaussian_noise(1, seed=1 << 64),
            lambda: gaussian_noise(1, seed=1, sigma=-1),
            lambda: gaussian_noise(1, seed=1, sigma=float("inf")),
            lambda: planted_linear(1, seed=1, slope=float("nan"), intercept=0),
            lambda: planted_linear(1, seed=1, slope=1, intercept=True),
            lambda: planted_linear(1, seed=0, slope=1e308, intercept=1.7e308),
        ]
        for i, fn in enumerate(calls):
            with self.subTest(i=i), self.assertRaises(ValueError):
                fn()
