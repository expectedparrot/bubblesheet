"""Fast checks against the EDSL renderer and the local Coopr checkout."""

import unittest
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from forms import SIZES
from guard import check
from run import classify, trial
from simulate import plan, generate, EFFECTS, WRITERS

SEED = 20261216


class SimulationChecks(unittest.TestCase):
    def test_design(self):
        matrix = [plan(SEED, i) for i in range(10000)]
        self.assertEqual(
            Counter(r["group"] for r in matrix),
            dict(ordinary=4000, writer=2000, capture=3000, combined=1000),
        )
        self.assertEqual(
            Counter(r["style"] for r in matrix if r["group"] == "writer"),
            {s: 200 for s in WRITERS},
        )
        capture = Counter(
            (k, t)
            for r in matrix
            if r["group"] == "capture"
            for k, t in r["effects"].items()
        )
        self.assertEqual(
            capture,
            {(effect, level / 10): 25 for level in range(1, 11) for effect in EFFECTS},
        )

    def test_decisions(self):
        p = dict(needs_review=False, expected={"topics": ["AI"]})
        guess = {"topics": []}
        self.assertEqual(classify(p, guess, {}), "wrong")
        self.assertEqual(classify(p, None, {"page": "bad"}), "retake")
        self.assertEqual(classify(p, guess, {"topics": "faint"}), "review")
        self.assertEqual(classify(p, p["expected"], {}), "exact")
        self.assertEqual(
            classify(dict(p, needs_review=True), p["expected"], {}), "ambiguous"
        )

    def test_ordinary_on_every_size(self):
        for i, size in enumerate(SIZES):
            with self.subTest(size=size):
                row = trial((SEED, i, None))
                self.assertEqual(row["size"], size)
                self.assertEqual(row["outcome"], "exact")

    def test_distinct_levels_same_answers(self):
        for start in (70, 80, 2660):
            cases = [generate(SEED, i) for i in range(start, start + 10)]
            self.assertEqual(len({data for data, _ in cases}), 10)
            self.assertTrue(
                all(r["expected"] == cases[0][1]["expected"] for _, r in cases)
            )

    def test_seed_replay(self):
        for i in (43, 90, 2665):
            self.assertEqual(generate(SEED, i), generate(SEED, i))
            self.assertNotEqual(generate(SEED, i)[0], generate(SEED + 1, i)[0])

    def test_review_experiment(self):
        # Allow the deployed scanner to acquire these checks in the future.
        with TemporaryDirectory() as root:
            out = Path(root)
            (out / "images").mkdir()
            for i, reason in [(0, None), (43, "extra ink"), (2665, "outline")]:
                row = trial((SEED, i, out / "images"))
                if reason and row["outcome"] in ("review", "retake"):
                    continue
                guard = check((out, row))
                if reason:
                    self.assertIn(reason, guard["reasons"])
                else:
                    self.assertEqual(guard["reasons"], [])

    def test_conflicting_intent(self):
        for i in [46, 47, 48]:
            row = trial((SEED, i, None))
            self.assertTrue(row["needs_review"])
            self.assertEqual(row["outcome"], "review")


if __name__ == "__main__":
    unittest.main()
