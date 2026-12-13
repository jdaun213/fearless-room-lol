"""Unit tests for the analysis layer (standard library unittest).

    python3 -m unittest discover -s tests -v
"""
from __future__ import annotations

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "server"))

from analysis import ROLES, DraftData  # noqa: E402


class DraftDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = DraftData()

    def test_dataset_loaded(self):
        self.assertGreater(self.d.meta["games"], 2000)
        self.assertGreaterEqual(len(self.d.teams), 40)
        self.assertGreater(len(self.d.champions), 100)

    def test_fearless_compliance(self):
        chk = self.d.meta["fearless_check"]
        self.assertTrue(chk["compliant"], chk)
        self.assertEqual(chk["same_team_champion_reuse_events"], 0)
        self.assertGreater(chk["multi_game_series"], 500)

    def test_team_lookup_is_case_insensitive(self):
        self.assertEqual(self.d.team("cloud9")["team"], self.d.team("Cloud9")["team"])
        with self.assertRaises(KeyError):
            self.d.team("Not A Team")

    def test_win_probability_bounds_and_prior(self):
        p = self.d.win_probability("Cloud9", "T1", [], [], "blue")
        self.assertGreater(p["prob"], 0.0)
        self.assertLess(p["prob"], 1.0)
        self.assertAlmostEqual(p["delta"], p["prob"] - p["prior"], places=4)
        # the same game seen from the opponent's chair must be the complement
        q = self.d.win_probability("T1", "Cloud9", [], [], "red")
        self.assertAlmostEqual(p["prob"] + q["prob"], 1.0, places=3)
        # and side matters: the same team is stronger on blue than on red
        r = self.d.win_probability("Cloud9", "T1", [], [], "red")
        self.assertGreater(p["prob"], r["prob"])

    def test_champion_presence_moves_probability(self):
        base = self.d.win_probability("Cloud9", "T1", [], [], "blue")["prob"]
        weights = self.d.model["champion_weights"]
        best = sorted(weights.items(), key=lambda kv: -kv[1])[0][0]
        worst = sorted(weights.items(), key=lambda kv: kv[1])[0][0]
        up = self.d.win_probability("Cloud9", "T1", [best], [], "blue")["prob"]
        down = self.d.win_probability("Cloud9", "T1", [worst], [], "blue")["prob"]
        self.assertGreater(up, base)
        self.assertLess(down, base)

    def test_ban_candidates_exclude_used_and_explain_themselves(self):
        recs = self.d.ban_candidates("T1", used={"Azir"}, limit=6)
        self.assertTrue(recs)
        names = [r["champion"] for r in recs]
        self.assertNotIn("Azir", names)
        self.assertEqual(len(names), len(set(names)))
        for r in recs:
            self.assertIn(r["role"], ROLES)
            self.assertGreaterEqual(r["n"], 2)
            self.assertTrue(r["reasons"])
            self.assertIsInstance(r["score"], float)

    def test_pick_candidates_respect_used_pool(self):
        our_pool = {c["champion"] for role in ROLES for c in self.d.team("Cloud9")["pools"][role]}
        used = set(sorted(our_pool)[:1])
        recs = self.d.pick_candidates("Cloud9", used=used, limit=5)
        self.assertTrue(recs)
        for r in recs:
            self.assertNotIn(r["champion"], used)

    def test_insights_have_evidence(self):
        ins = self.d.insights("T1", "Cloud9")
        self.assertGreaterEqual(len(ins), 4)
        kinds = {i["kind"] for i in ins}
        self.assertIn("comfort", kinds)
        self.assertIn("depletion", kinds)
        for i in ins:
            self.assertTrue(i["title"])
            self.assertTrue(i["body"])
            self.assertIsInstance(i["evidence"], dict)

    def test_head_to_head_is_symmetric(self):
        a = self.d.h2h("T1", "Cloud9", limit_games=40)
        b = self.d.h2h("Cloud9", "T1", limit_games=40)
        self.assertEqual(a["games"], b["games"])
        self.assertEqual(a["a_game_wins"], b["b_game_wins"])

    def test_pools_are_role_ordered_and_sized(self):
        t = self.d.team("T1")
        for role in ROLES:
            self.assertIn(role, t["pools"])
            for champ in t["pools"][role]:
                self.assertGreaterEqual(champ["picks"], 1)
                self.assertLessEqual(champ["win_rate"], 1.0)


if __name__ == "__main__":
    unittest.main()
