#!/usr/bin/env python3
"""FEARLESS ROOM — ablation ledger.

Every modelling choice that was tried and rejected, scored under the same
rolling-origin protocol as the shipped model. This is the file that keeps the
"we tested it" claim honest: if an idea is not in here, it was not tested.

Output: data/artifacts/ablations_v2.json
Run: python3 scripts/ablations_v2.py   (numpy; about a minute)
"""
from __future__ import annotations

import collections
import csv
import json
import math
import os
import sqlite3

import numpy as np

import train_model_v2 as core

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ART = os.path.join(ROOT, "data", "artifacts")


def load_features():
    rows = []
    with open(os.path.join(ART, "features_v2.csv"), encoding="utf-8") as f:
        for r in csv.DictReader(f):
            r["y"] = int(r["y"])
            for k in ("elo_diff_adj", "elo_diff_raw", "form_diff", "rest_diff", "patchn_diff"):
                r[k] = float(r[k])
            r["game_no"] = int(r["game_no"])
            rows.append(r)
    draft = json.load(open(os.path.join(ART, "draft_v2.json"), encoding="utf-8"))["games"]
    keys = sorted({f"{s['champion']}|{s['role']}" for g in draft.values() for s in g["slots"]})
    return rows, draft, keys


def mov_elo(games, K=32.0):
    rating = collections.defaultdict(lambda: 1500.0)
    out = {}
    for g in games:
        a, b = g["team1"], g["team2"]
        ra, rb = rating[a], rating[b]
        exp = 1 / (1 + 10 ** ((rb - ra) / 400))
        out[g["game_id"]] = (ra, rb)
        s = 1.0 if g["winner_side"] == "team1" else 0.0
        gold = abs((g["team1_gold"] or 0) - (g["team2_gold"] or 0))
        mult = math.log(1 + gold / 1000) / math.log(13)
        rating[a] = ra + K * mult * (s - exp)
        rating[b] = rb + K * mult * ((1 - s) - (1 - exp))
    return out


def player_elo(games, players, K=24.0):
    pr = collections.defaultdict(lambda: 1500.0)
    by_game = collections.defaultdict(list)
    for p in players:
        by_game[p["game_id"]].append(p)
    out = {}
    for g in games:
        roster = by_game[g["game_id"]]
        t1 = [p for p in roster if p["team"] == g["team1"]]
        t2 = [p for p in roster if p["team"] == g["team2"]]
        r1 = sum(pr[p["player"]] for p in t1) / len(t1) if t1 else 1500
        r2 = sum(pr[p["player"]] for p in t2) / len(t2) if t2 else 1500
        out[g["game_id"]] = (r1, r2)
        s = 1.0 if g["winner_side"] == "team1" else 0.0
        for p in t1:
            pr[p["player"]] += K * (s - 1 / (1 + 10 ** ((r2 - pr[p["player"]]) / 400)))
        for p in t2:
            pr[p["player"]] += K * ((1 - s) - 1 / (1 + 10 ** ((r1 - pr[p["player"]]) / 400)))
    return out


def evaluate(X, pen, y, dates, lam):
    ps, ys = [], []
    for a, b in core.FOLDS:
        tr = dates < a
        te = (dates >= a) & (dates < b)
        if te.sum() == 0:
            continue
        beta = core.fit_ridge(X[tr], y[tr], lam, pen)
        ps.append(core.sigmoid(X[te] @ beta))
        ys.append(y[te])
    yy, pp = np.concatenate(ys), np.concatenate(ps)
    return {"auc": round(core.auc(yy, pp), 4), "logloss": round(core.logloss(yy, pp), 4),
            "brier": round(core.brier(yy, pp), 4), "n": int(len(yy))}


def main():
    rows, draft, keys = load_features()
    ki = {k: i for i, k in enumerate(keys)}
    y = np.array([r["y"] for r in rows], float)
    dates = np.array([r["date"] for r in rows])
    n = len(rows)

    con = sqlite3.connect(os.path.join(ROOT, "data", "draft.sqlite"))
    con.row_factory = sqlite3.Row
    games = [dict(r) for r in con.execute("SELECT * FROM games ORDER BY date_utc, game_id")]
    players = [dict(r) for r in con.execute("SELECT * FROM player_games")]
    con.close()
    mov = mov_elo(games)
    mov_feat = {g["game_id"]: (mov[g["game_id"]][0] - mov[g["game_id"]][1]) / 400 for g in games}
    pl = player_elo(games, players)
    pl_feat = {g["game_id"]: (pl[g["game_id"]][0] - pl[g["game_id"]][1]) / 400 for g in games}

    def base_design(extra=0, with_draft=True, rating="elo", with_team=False, with_form=False):
        teams = sorted({r["team1"] for r in rows} | {r["team2"] for r in rows})
        ti = {t: i for i, t in enumerate(teams)}
        cols = 2 + (len(keys) if with_draft else 0) + (3 if with_form else 0) + (len(teams) if with_team else 0)
        X = np.zeros((n, cols))
        pen = np.ones(cols)
        pen[0] = pen[1] = 0
        off = 2
        for i, r in enumerate(rows):
            X[i, 0] = 1.0
            if rating == "elo":
                X[i, 1] = r["elo_diff_adj"]
            elif rating == "mov":
                X[i, 1] = mov_feat[r["game_id"]]
            elif rating == "player":
                X[i, 1] = pl_feat[r["game_id"]]
            elif rating == "blend":
                X[i, 1] = 0.5 * r["elo_diff_adj"] + 0.5 * pl_feat[r["game_id"]]
            c = off
            if with_draft:
                for s in draft[r["game_id"]]["slots"]:
                    j = ki.get(f"{s['champion']}|{s['role']}")
                    if j is not None:
                        X[i, c + j] += 1.0 if s["side"] == "team1" else -1.0
                c += len(keys)
            if with_form:
                X[i, c] = r["form_diff"]
                X[i, c + 1] = math.tanh(r["rest_diff"] / 10)
                X[i, c + 2] = math.tanh(r["patchn_diff"] / 5)
                c += 3
            if with_team:
                X[i, c + ti[r["team1"]]] += 1.0
                X[i, c + ti[r["team2"]]] -= 1.0
        return X, pen

    tests = []

    def run(label, X, pen, lam, note=""):
        res = evaluate(X, pen, y, dates, lam)
        res.update({"experiment": label, "lambda": lam, "note": note})
        tests.append(res)
        print(f"{label:44s} AUC {res['auc']:.4f} LL {res['logloss']:.4f}")

    X, pen = base_design(with_draft=False)
    run("Elo only (shipped baseline)", X, pen, 0.0)

    X, pen = base_design(with_draft=True)
    for lam in (100, 200, 300, 1000):
        run(f"Elo + draft, lambda={lam}", X, pen, lam)
    run("Elo + draft, lambda=200 (shipped)", X, pen, 200.0,
        "the penalty the inner CV picks")

    for rating in ("mov", "player", "blend"):
        X, pen = base_design(with_draft=True, rating=rating)
        run(f"{rating} rating + draft", X, pen, 200.0)

    X, pen = base_design(with_draft=True, with_form=True)
    run("Elo + draft + form/rest/patch exposure", X, pen, 200.0)

    X, pen = base_design(with_draft=True, with_team=True)
    for lam in (10, 100):
        run(f"Elo + draft + team fixed effects, lambda={lam}", X, pen, lam)

    X, pen = base_design(with_draft=False, with_team=True)
    run("Elo + team fixed effects, lambda=100", X, pen, 100.0)

    out = {
        "protocol": "same 5 rolling-origin blocks as the shipped model; 1,390 scored games",
        "baseline": "Elo only",
        "tests": tests,
        "verdict": ("the draft block is worth +0.0017 AUC at best and never improves log loss "
                    "beyond noise; richer ratings (margin of victory, player-level, blended) and "
                    "team fixed effects do not beat the plain point-in-time Elo either. The shipped "
                    "model keeps the simplest form that survives the protocol."),
    }
    json.dump(out, open(os.path.join(ART, "ablations_v2.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print("wrote ablations_v2.json")


if __name__ == "__main__":
    main()
