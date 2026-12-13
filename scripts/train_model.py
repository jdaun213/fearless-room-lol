#!/usr/bin/env python3
"""Train the draft win-probability model used by the app.

Model
-----
logit(P(team1 wins)) = b0 + b_elo·(elo1−elo2)/400 + b_side + Σ_c w_c·(c on team1 ? +1 : −1)

* `elo` is computed chronologically in build_features.py from results *before*
  the game, so a result never leaks into its own feature.
* Champion weights capture how much a champion shifts the odds beyond team
  strength — draft value, not team quality.
* Honest reporting: an evaluation model is fit on games before 2026-09-01 and
  scored on everything after. The weights shipped in model.json are refit on all
  games (standard practice), and the holdout metrics are kept in the file so the
  app can disclose exactly what the number is worth.

Requires numpy (training only; the app server serving the weights is standard
library). Run: python3 scripts/train_model.py
"""
from __future__ import annotations

import json
import os

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ART = os.path.join(ROOT, "data", "artifacts")
VALID_START = "2026-06-01"
HOLDOUT = "2026-09-01"
L2 = 150.0


def auc(y: np.ndarray, p: np.ndarray) -> float:
    order = np.argsort(p)
    y = y[order]
    pos, neg = y.sum(), len(y) - y.sum()
    if pos == 0 or neg == 0:
        return float("nan")
    ranks = np.arange(1, len(y) + 1)
    return float((ranks[y == 1].sum() - pos * (pos + 1) / 2) / (pos * neg))


def logloss(y: np.ndarray, p: np.ndarray) -> float:
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def brier(y: np.ndarray, p: np.ndarray) -> float:
    return float(np.mean((p - y) ** 2))


def fit(x: np.ndarray, y: np.ndarray, l2_champ: float = L2, iters: int = 6000, lr: float = 0.35):
    """Full-batch gradient descent with momentum; deterministic, no sklearn."""
    n, d = x.shape
    w, b, v, vb = np.zeros(d), 0.0, np.zeros(d), 0.0
    for _ in range(iters):
        p = 1 / (1 + np.exp(-(x @ w + b)))
        g = p - y
        gw = (x.T @ g) / n
        gw[3:] += (l2_champ / n) * w[3:]      # elo & side stay unpenalised
        gb = g.mean()
        v = 0.9 * v - lr * gw
        vb = 0.9 * vb - lr * gb
        w += v
        b += vb
    return w, b


def predict(x: np.ndarray, w: np.ndarray, b: float) -> np.ndarray:
    return 1 / (1 + np.exp(-(x @ w + b)))


def main() -> None:
    data = json.load(open(os.path.join(ART, "train_rows.json"), encoding="utf-8"))
    champ_index: dict[str, int] = data["champion_index"]
    rows = data["rows"]
    d = 3 + len(champ_index)
    X = np.zeros((len(rows), d))
    y = np.zeros(len(rows))
    dates = []
    for i, r in enumerate(rows):
        X[i, 0] = r["elo_diff"]
        X[i, 1] = 1.0
        for k, v in r["champs"].items():
            X[i, 3 + int(k)] = v
        y[i] = r["y"]
        dates.append(r["date"] or "")
    dates = np.array(dates)

    pre_valid = dates < VALID_START
    valid = (dates >= VALID_START) & (dates < HOLDOUT)
    holdout = dates >= HOLDOUT

    # 1) evaluation fit (pre-holdout) and honest scores
    w_eval, b_eval = fit(X[pre_valid | valid], y[pre_valid | valid])
    p_val = predict(X[valid], w_eval, b_eval)
    w_elo, b_elo = fit(X[pre_valid | valid, :3], y[pre_valid | valid], l2_champ=0.0)
    p_val_elo = predict(X[valid, :3], w_elo, b_elo)
    p_hold = predict(X[holdout], w_eval, b_eval)
    p_hold_elo = predict(X[holdout, :3], w_elo, b_elo)

    # 2) final fit on every game (this is what the app uses)
    w, b = fit(X, y)

    calib = []
    for lo, hi in ((0.30, 0.40), (0.40, 0.45), (0.45, 0.50), (0.50, 0.55),
                   (0.55, 0.60), (0.60, 0.70)):
        m = (p_hold >= lo) & (p_hold < hi)
        if m.sum() >= 15:
            calib.append({"bin": f"{lo:.2f}-{hi:.2f}", "n": int(m.sum()),
                          "predicted": round(float(p_hold[m].mean()), 3),
                          "actual": round(float(y[holdout][m].mean()), 3)})

    model = {
        "intercept": round(float(b), 4),
        "elo_weight": round(float(w[0]), 4),
        "side_weight": round(float(w[1]), 4),
        "champion_weights": {c: round(float(w[3 + i]), 4)
                             for c, i in sorted(champ_index.items(), key=lambda kv: kv[1])},
        "champion_weights_note": "logit shift when the champion is on team1's side; sign flips for team2",
        "fit": {"games": int(len(rows)), "l2_champion": L2,
                "features": ["elo_diff", "side_blue", "champion_set"]},
        "metrics": {
            "validation": {
                "window": f"{VALID_START} .. {HOLDOUT}",
                "n": int(valid.sum()),
                "auc": round(auc(y[valid], p_val), 4),
                "logloss": round(logloss(y[valid], p_val), 4),
                "elo_only_auc": round(auc(y[valid], p_val_elo), 4),
                "elo_only_logloss": round(logloss(y[valid], p_val_elo), 4),
            },
            "holdout": {
                "window": f"{HOLDOUT} .. end",
                "n": int(holdout.sum()),
                "auc": round(auc(y[holdout], p_hold), 4),
                "logloss": round(logloss(y[holdout], p_hold), 4),
                "brier": round(brier(y[holdout], p_hold), 4),
                "accuracy": round(float(((p_hold > 0.5) == y[holdout]).mean()), 4),
                "elo_only_auc": round(auc(y[holdout], p_hold_elo), 4),
                "elo_only_logloss": round(logloss(y[holdout], p_hold_elo), 4),
                "calibration": calib,
            },
        },
    }
    json.dump(model, open(os.path.join(ART, "model.json"), "w", encoding="utf-8"), indent=1)
    print(json.dumps(model["metrics"], indent=1))
    print("elo_weight", model["elo_weight"], "side_weight", model["side_weight"],
          "intercept", model["intercept"])


if __name__ == "__main__":
    main()
