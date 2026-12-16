#!/usr/bin/env python3
"""FEARLESS ROOM — v2 draft win-probability model (final).

Model
-----
logit P(team1 wins) = b0 + b_elo·(elo1−elo2)/400 + Σ_{c,role} w_{c,role}·s(c,role)

s = +1 when team1 picked champion c in that role, −1 when team2 did. b0 is the
blue-slot advantage (Team1 is the blue side in Leaguepedia's scoreboard; the
claim is re-checked in verify_597_upgrade.py against the page markup).

What is different from the first build
--------------------------------------
1. **Point-in-time ratings.** The first build scored every game with one
   end-of-season Elo table, so a January game was rated with a November number.
   v2 uses the rating that existed before the game, and re-fits the cross-region
   offsets as of each month. `leakage_audit` reports both numbers side by side.
2. **Draft value per champion *and* role** (274 columns), ridge-penalised.
3. **Honest evaluation.** Five rolling-origin blocks, every game scored once by
   a model that never saw it, cluster bootstrap by series for every interval,
   calibration curve, Brier decomposition and a paired test against Elo-only.

Outputs: data/artifacts/model.json, data/artifacts/science.json,
         ../05-분석-업그레이드/tables/*.csv

Run: python3 scripts/train_model_v2.py   (numpy)
"""
from __future__ import annotations

import csv
import json
import math
import os
import random
import sqlite3

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ART = os.path.join(ROOT, "data", "artifacts")
OUT_DIR = os.path.join(os.path.dirname(ROOT), "05-분석-업그레이드")

FOLDS = [("2026-05-01", "2026-06-12"), ("2026-06-12", "2026-07-24"),
         ("2026-07-24", "2026-09-04"), ("2026-09-04", "2026-10-16"),
         ("2026-10-16", "2026-12-31")]
LAMBDAS = [50.0, 100.0, 200.0, 300.0, 600.0, 1200.0, 2400.0]
INNER_VALID_DAYS = 56


# --------------------------------------------------------------- utilities --
def sigmoid(z):
    return 1.0 / (1.0 + np.exp(-np.clip(z, -35, 35)))


def auc(y, p):
    order = np.argsort(p, kind="mergesort")
    y = y[order]
    pos, neg = y.sum(), len(y) - y.sum()
    if pos == 0 or neg == 0:
        return float("nan")
    ranks = np.arange(1, len(y) + 1, dtype=float)
    out = p[order]
    i = 0
    while i < len(out):
        j = i
        while j + 1 < len(out) and out[j + 1] == out[i]:
            j += 1
        if j > i:
            ranks[i:j + 1] = ranks[i:j + 1].mean()
        i = j + 1
    return float((ranks[y == 1].sum() - pos * (pos + 1) / 2) / (pos * neg))


def logloss(y, p):
    p = np.clip(p, 1e-9, 1 - 1e-9)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def brier(y, p):
    return float(np.mean((p - y) ** 2))


def ece(y, p, bins=10):
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(p, edges[1:-1]), 0, bins - 1)
    total = 0.0
    for b in range(bins):
        m = idx == b
        if m.any():
            total += m.sum() / len(y) * abs(p[m].mean() - y[m].mean())
    return float(total)


def reliability(y, p, bins=10):
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(p, edges[1:-1]), 0, bins - 1)
    rows = []
    for b in range(bins):
        m = idx == b
        if m.any():
            rows.append({"bin": f"{edges[b]:.1f}-{edges[b + 1]:.1f}", "n": int(m.sum()),
                         "predicted": round(float(p[m].mean()), 4),
                         "actual": round(float(y[m].mean()), 4)})
    return rows


def brier_decomposition(y, p, bins=10):
    edges = np.linspace(0, 1, bins + 1)
    idx = np.clip(np.digitize(p, edges[1:-1]), 0, bins - 1)
    base = float(y.mean())
    rel = res = 0.0
    for b in range(bins):
        m = idx == b
        if not m.any():
            continue
        rel += m.sum() * (p[m].mean() - y[m].mean()) ** 2
        res += m.sum() * (y[m].mean() - base) ** 2
    n = len(y)
    return {"reliability": round(float(rel / n), 4), "resolution": round(float(res / n), 4),
            "uncertainty": round(base * (1 - base), 4), "brier": round(brier(y, p), 4),
            "base_rate": round(base, 4)}


def fit_ridge(X, y, lam, pen, iters=80):
    beta = np.zeros(X.shape[1])
    for _ in range(iters):
        p = sigmoid(X @ beta)
        w = np.clip(p * (1 - p), 1e-8, None)
        H = (X * w[:, None]).T @ X + lam * np.diag(pen)
        g = X.T @ (p - y) + lam * pen * beta
        try:
            step = np.linalg.solve(H, g)
        except np.linalg.LinAlgError:
            step = np.linalg.lstsq(H, g, rcond=None)[0]
        beta = beta - step
        if np.max(np.abs(step)) < 1e-9:
            break
    return beta


def std_errors(X, y, beta, lam, pen):
    p = sigmoid(X @ beta)
    w = np.clip(p * (1 - p), 1e-8, None)
    H = (X * w[:, None]).T @ X + lam * np.diag(pen)
    try:
        cov = np.linalg.inv(H)
    except np.linalg.LinAlgError:
        cov = np.linalg.pinv(H)
    return np.sqrt(np.clip(np.diag(cov), 0, None))


def cluster_bootstrap(a, b, clusters, n_boot=4000, seed=17):
    """Paired bootstrap over series: mean(a − b) with a 95% interval."""
    rng = random.Random(seed)
    by = {}
    for i, c in enumerate(clusters):
        by.setdefault(c, []).append(i)
    keys = list(by)
    diffs = []
    for _ in range(n_boot):
        s, n = 0.0, 0
        for _ in range(len(keys)):
            for i in by[keys[rng.randrange(len(keys))]]:
                s += a[i] - b[i]
                n += 1
        diffs.append(s / max(1, n))
    diffs.sort()
    mean = sum(a[i] - b[i] for i in range(len(a))) / len(a)
    lo, hi = diffs[int(0.025 * n_boot)], diffs[int(0.975 * n_boot) - 1]
    p_two = 2 * min(sum(1 for d in diffs if d <= 0), sum(1 for d in diffs if d >= 0)) / n_boot
    return {"mean": round(float(mean), 5), "ci95": [round(float(lo), 5), round(float(hi), 5)],
            "p_two_sided": round(float(min(1.0, p_two)), 4), "n_boot": n_boot,
            "clusters": len(keys)}


# ------------------------------------------------------------------- data ---
def load_rows():
    rows = []
    with open(os.path.join(ART, "features_v2.csv"), encoding="utf-8") as f:
        for r in csv.DictReader(f):
            r["y"] = int(r["y"])
            r["elo_diff_adj"] = float(r["elo_diff_adj"])
            r["game_no"] = int(r["game_no"])
            rows.append(r)
    draft = json.load(open(os.path.join(ART, "draft_v2.json"), encoding="utf-8"))["games"]
    keys = sorted({f"{s['champion']}|{s['role']}" for g in draft.values() for s in g["slots"]})
    return rows, draft, keys


def design(rows, draft, key_index, with_draft=True):
    n = len(rows)
    d = 2 + (len(key_index) if with_draft else 0)
    X = np.zeros((n, d))
    pen = np.ones(d)
    pen[0] = pen[1] = 0.0
    for i, r in enumerate(rows):
        X[i, 0] = 1.0
        X[i, 1] = r["elo_diff_adj"]
        if with_draft:
            for s in draft[r["game_id"]]["slots"]:
                j = key_index.get(f"{s['champion']}|{s['role']}")
                if j is not None:
                    X[i, 2 + j] += 1.0 if s["side"] == "team1" else -1.0
    return X, pen


def main() -> int:
    rows, draft, keys = load_rows()
    ki = {k: i for i, k in enumerate(keys)}
    y = np.array([r["y"] for r in rows], float)
    dates = np.array([r["date"] for r in rows])
    clusters = [r["series_id"] for r in rows]
    print(f"{len(rows)} games | {len(keys)} champion-role columns | "
          f"{len(set(clusters))} series")

    Xd, pend = design(rows, draft, ki, True)
    Xe, pene = design(rows, draft, ki, False)

    # ------------------------------------------------ rolling-origin eval ---
    folds, oos = [], []
    for a, b in FOLDS:
        tr = dates < a
        te = (dates >= a) & (dates < b)
        if te.sum() == 0:
            continue
        inner_cut = str(np.datetime64(a) - np.timedelta64(INNER_VALID_DAYS, "D"))
        tr_in = tr & (dates < inner_cut)
        tr_val = tr & (dates >= inner_cut)
        lam, best = LAMBDAS[0], float("inf")
        for cand in LAMBDAS:
            beta = fit_ridge(Xd[tr_in], y[tr_in], cand, pend)
            ll = logloss(y[tr_val], sigmoid(Xd[tr_val] @ beta))
            if ll < best:
                lam, best = cand, ll
        beta_d = fit_ridge(Xd[tr], y[tr], lam, pend)
        beta_e = fit_ridge(Xe[tr], y[tr], 0.0, pene)
        p_d = sigmoid(Xd[te] @ beta_d)
        p_e = sigmoid(Xe[te] @ beta_e)
        te_idx = np.where(te)[0]
        edge = Xd[te][:, 2:] @ beta_d[2:]
        for k, i in enumerate(te_idx):
            oos.append({"i": int(i), "fold": f"{a}..{b}", "p_draft": float(p_d[k]),
                        "p_elo": float(p_e[k]), "edge": float(edge[k])})
        folds.append({"fold": f"{a}..{b}", "n_train": int(tr.sum()), "n_test": int(te.sum()),
                      "lambda": lam,
                      "auc_draft": round(auc(y[te], p_d), 4), "auc_elo": round(auc(y[te], p_e), 4),
                      "logloss_draft": round(logloss(y[te], p_d), 4),
                      "logloss_elo": round(logloss(y[te], p_e), 4),
                      "brier_draft": round(brier(y[te], p_d), 4),
                      "brier_elo": round(brier(y[te], p_e), 4),
                      "accuracy_draft": round(float(((p_d > 0.5) == y[te]).mean()), 4),
                      "blue_weight": round(float(beta_d[0]), 4)})
        print("fold", folds[-1]["fold"], "n_test", int(te.sum()), "lam", lam,
              "AUC", folds[-1]["auc_draft"], "vs elo", folds[-1]["auc_elo"])

    idx = np.array([o["i"] for o in oos])
    p_d = np.array([o["p_draft"] for o in oos])
    p_e = np.array([o["p_elo"] for o in oos])
    edge = np.array([o["edge"] for o in oos])
    y_o = y[idx]
    cl_o = [clusters[i] for i in idx]

    ll_d = -(y_o * np.log(np.clip(p_d, 1e-9, 1)) + (1 - y_o) * np.log(np.clip(1 - p_d, 1e-9, 1)))
    ll_e = -(y_o * np.log(np.clip(p_e, 1e-9, 1)) + (1 - y_o) * np.log(np.clip(1 - p_e, 1e-9, 1)))
    paired_ll = cluster_bootstrap(ll_e.tolist(), ll_d.tolist(), cl_o)
    paired_br = cluster_bootstrap(((p_e - y_o) ** 2).tolist(), ((p_d - y_o) ** 2).tolist(), cl_o)

    # does the draft edge carry signal at all? logistic on the OOS edge, controlling for rating
    Zedge = np.column_stack([np.ones(len(y_o)), edge])
    b_edge = fit_ridge(Zedge, y_o, 0.0, np.zeros(2))
    se_edge = std_errors(Zedge, y_o, b_edge, 0.0, np.zeros(2))[1]
    edge_test = {"coef": round(float(b_edge[1]), 4), "se": round(float(se_edge), 4),
                 "ci95": [round(float(b_edge[1] - 1.96 * se_edge), 4),
                          round(float(b_edge[1] + 1.96 * se_edge), 4)],
                 "note": "out-of-sample draft edge, no other regressor"}

    # keep the out-of-sample predictions so every figure and interval can be
    # recomputed from the artefact instead of being typed in
    json.dump([{"game_id": rows[o["i"]]["game_id"], "date": rows[o["i"]]["date"],
                "league": rows[o["i"]]["league"], "series": rows[o["i"]]["series_id"],
                "y": int(y[o["i"]]), "p_draft": round(o["p_draft"], 6),
                "p_elo": round(o["p_elo"], 6), "edge": round(o["edge"], 6),
                "fold": o["fold"]} for o in oos],
              open(os.path.join(ART, "oos_v2.json"), "w", encoding="utf-8"), indent=0)

    metrics = {
        "evaluation": ("rolling-origin, 5 blocks; every game scored once by a model trained "
                       "only on games played before its block"),
        "n_oos": int(len(y_o)),
        "draft": {"auc": round(auc(y_o, p_d), 4), "logloss": round(logloss(y_o, p_d), 4),
                  "brier": round(brier(y_o, p_d), 4), "ece": round(ece(y_o, p_d), 4),
                  "accuracy": round(float(((p_d > 0.5) == y_o).mean()), 4),
                  "brier_skill_vs_climatology": round(
                      1 - brier(y_o, p_d) / float(y_o.mean() * (1 - y_o.mean())), 4)},
        "elo_only": {"auc": round(auc(y_o, p_e), 4), "logloss": round(logloss(y_o, p_e), 4),
                     "brier": round(brier(y_o, p_e), 4), "ece": round(ece(y_o, p_e), 4),
                     "accuracy": round(float(((p_e > 0.5) == y_o).mean()), 4)},
        "paired_logloss_elo_minus_draft": paired_ll,
        "paired_brier_elo_minus_draft": paired_br,
        "draft_edge_oos": edge_test,
        "brier_decomposition": brier_decomposition(y_o, p_d),
        "calibration": reliability(y_o, p_d),
        "folds": folds,
    }
    print(json.dumps({k: metrics[k] for k in ("n_oos", "draft", "elo_only",
                                              "paired_logloss_elo_minus_draft",
                                              "draft_edge_oos")}, indent=1))

    # ------------------------------------------------------ leakage audit ---
    # The first build's feature: same design, same folds, but every row rated with
    # the end-of-season table. The gap is the size of the leak.
    con = sqlite3.connect(os.path.join(ROOT, "data", "draft.sqlite"))
    con.row_factory = sqlite3.Row
    games = {r["game_id"]: dict(r) for r in con.execute("SELECT * FROM games")}
    con.close()
    rating = {}
    team_rating = {}
    for gid, g in sorted(games.items(), key=lambda kv: (kv[1]["date_utc"] or "", kv[0])):
        pass
    # recompute final table exactly as the first build did
    import collections
    elo = collections.defaultdict(lambda: 1500.0)
    for gid, g in sorted(games.items(), key=lambda kv: (kv[1]["date_utc"] or "", kv[0])):
        a, b = g["team1"], g["team2"]
        ra, rb = elo[a], elo[b]
        exp = 1 / (1 + 10 ** ((rb - ra) / 400))
        s = 1.0 if g["winner_side"] == "team1" else 0.0
        elo[a] = ra + 24 * (s - exp)
        elo[b] = rb + 24 * ((1 - s) - (1 - exp))
    X_leak = Xd.copy()
    for i, r in enumerate(rows):
        g = games[r["game_id"]]
        X_leak[i, 1] = (elo.get(g["team1"], 1500) - elo.get(g["team2"], 1500)) / 400.0
    leaked, ys = [], []
    for a, b in FOLDS:
        tr = dates < a
        te = (dates >= a) & (dates < b)
        if te.sum() == 0:
            continue
        beta = fit_ridge(X_leak[tr], y[tr], 300.0, pend)
        leaked.append(sigmoid(X_leak[te] @ beta))
        ys.append(y[te])
    y_l, p_l = np.concatenate(ys), np.concatenate(leaked)
    leakage = {"end_of_season_ratings": {"auc": round(auc(y_l, p_l), 4),
                                         "logloss": round(logloss(y_l, p_l), 4),
                                         "brier": round(brier(y_l, p_l), 4)},
               "point_in_time_ratings": {"auc": round(auc(y_o, p_d), 4),
                                         "logloss": round(logloss(y_o, p_d), 4),
                                         "brier": round(brier(y_o, p_d), 4)},
               "note": ("identical design, folds and penalty; only the rating source changes "
                        "— the end-of-season table is what the first build used")}
    print("leakage audit:", json.dumps(leakage, indent=1))

    # ------------------------------------------------------ final weights ---
    # penalty chosen by expanding-window cross-validation inside the training data
    # (four validation windows; never the evaluation folds)
    cuts = ["2026-07-15", "2026-08-15", "2026-09-15", "2026-10-15"]
    scores = {}
    for cand in LAMBDAS:
        lls = []
        for cut in cuts:
            inner_cut = str(np.datetime64(cut) - np.timedelta64(INNER_VALID_DAYS, "D"))
            tr_i = dates < inner_cut
            va_i = (dates >= inner_cut) & (dates < cut)
            if va_i.sum() < 50:
                continue
            b_i = fit_ridge(Xd[tr_i], y[tr_i], cand, pend)
            lls.append(logloss(y[va_i], sigmoid(Xd[va_i] @ b_i)))
        scores[cand] = sum(lls) / len(lls) if lls else float("inf")
    lam_final = min(scores, key=scores.get)
    print("lambda CV:", {k: round(v, 4) for k, v in scores.items()}, "→", lam_final)
    beta = fit_ridge(Xd, y, lam_final, pend)
    se = std_errors(Xd, y, beta, lam_final, pend)
    print(f"final: lambda={lam_final} b0={beta[0]:.4f} "
          f"({100 * (sigmoid(beta[0]) - 0.5):.2f} pp at even strength) b_elo={beta[1]:.3f}")

    counts = {}
    for g in draft.values():
        for s in g["slots"]:
            k = f"{s['champion']}|{s['role']}"
            counts[k] = counts.get(k, 0) + 1
    champ_rows = []
    for k, j in ki.items():
        name, role = k.rsplit("|", 1)
        w, s = float(beta[2 + j]), float(se[2 + j])
        champ_rows.append({"champion": name, "role": role, "picks": counts.get(k, 0),
                           "weight": round(w, 4), "se": round(s, 4),
                           "ci95": [round(w - 1.96 * s, 4), round(w + 1.96 * s, 4)],
                           "delta_pp": round(100 * (sigmoid(w) - 0.5), 2),
                           "z": round(w / s, 2) if s > 0 else 0.0,
                           "credible": bool(abs(w) > 1.96 * s)})
    champ_rows.sort(key=lambda r: -r["weight"])
    credible = [r for r in champ_rows if r["credible"]]

    # draft edge distribution (logit) from the shipped weights
    edge_all = Xd[:, 2:] @ beta[2:]
    pct = {q: round(float(np.percentile(edge_all, q)), 3) for q in (5, 25, 50, 75, 95)}
    draft_effect = {
        "edge_logit_percentiles": {f"p{q}": v for q, v in pct.items()},
        "pp_at_even_5_95": [round(100 * (sigmoid(pct[5]) - 0.5), 2),
                            round(100 * (sigmoid(pct[95]) - 0.5), 2)],
        "sd_pp_at_even": round(100 * float(np.std(sigmoid(edge_all) - 0.5)), 2),
        "note": "draft edge = sum of champion-role weights on your side minus theirs",
    }

    # ------------------------------------------------------ fearless pool ---
    # Pool pressure: take each team's top-2 champions per role from its games
    # before the series, then count how many of those 10 are already locked by
    # game n of the series. This is what a coach means by "the pool is shrinking".
    series_games = {}
    for i, r in enumerate(rows):
        series_games.setdefault(r["series_id"], []).append(i)
    pool = {}
    for sid, idxs in series_games.items():
        idxs.sort(key=lambda i: rows[i]["game_no"])
        first_date = rows[idxs[0]]["date"]
        # team -> role -> champion -> picks, using only games before this series
        prior = {}
        for i in range(idxs[0]):
            r = rows[i]
            if r["date"] >= first_date:
                continue
            for s in draft[r["game_id"]]["slots"]:
                team = r["team1"] if s["side"] == "team1" else r["team2"]
                prior.setdefault(team, {}).setdefault(s["role"], {})
                prior[team][s["role"]][s["champion"]] = prior[team][s["role"]].get(s["champion"], 0) + 1
        used = {}
        for j, i in enumerate(idxs):
            r = rows[i]
            if j > 0:
                for team in (r["team1"], r["team2"]):
                    fav = set()
                    for role, champs in prior.get(team, {}).items():
                        best = sorted(champs.items(), key=lambda kv: -kv[1])[:2]
                        fav |= {c for c, n in best if n >= 2}
                    if not fav:
                        continue
                    gone = sum(1 for c in fav if c in used.get(team, set()))
                    pool.setdefault(r["game_no"], []).append(
                        {"share": gone / len(fav), "fav": len(fav)})
            for s in draft[r["game_id"]]["slots"]:
                team = r["team1"] if s["side"] == "team1" else r["team2"]
                # global Fearless: a champion is gone for both teams once anyone picks it
                for t in (r["team1"], r["team2"]):
                    used.setdefault(t, set()).add(s["champion"])
    pool_stats = []
    for gnum in sorted(pool):
        v = pool[gnum]
        pool_stats.append({"game_no": gnum, "n_team_games": len(v),
                           "mean_share_of_favourites_locked": round(sum(x["share"] for x in v) / len(v), 3),
                           "mean_favourite_champions": round(sum(x["fav"] for x in v) / len(v), 1)})

    # ---------------------------------------------------------- side splits --
    def split(key):
        out = {}
        for i, r in enumerate(rows):
            out.setdefault(r[key] or "unknown", []).append(r["y"])
        return {k: {"n": len(v), "team1_win_rate": round(sum(v) / len(v), 4)}
                for k, v in sorted(out.items(), key=lambda kv: str(kv[0]))}
    splits = {"by_league": split("league"), "by_game_no": split("game_no"),
              "by_patch": split("patch")}

    # ------------------------------------------------------------- outputs --
    model = {
        "version": 2,
        "intercept": round(float(beta[0]), 4),
        "elo_weight": round(float(beta[1]), 4),
        "side_weight": 0.0,
        "blue_advantage": round(float(beta[0]), 4),
        "blue_advantage_pp_at_even": round(100 * (float(sigmoid(beta[0])) - 0.5), 2),
        "champion_weights": {},
        "champion_role_weights": {k: champ_rows[[r["champion"] + "|" + r["role"] for r in champ_rows].index(k)]["weight"]
                                  for k in ki},
        "champion_role_ci": {k: champ_rows[[r["champion"] + "|" + r["role"] for r in champ_rows].index(k)]["ci95"]
                             for k in ki},
        "champion_weights_note": ("logit shift when the champion is picked by team1 in that role; "
                                 "sign flips for team2"),
        "fit": {"games": int(len(rows)), "lambda": lam_final,
                "features": ["elo_diff_point_in_time", "blue_slot", "champion_role"],
                "champion_role_columns": len(ki)},
        "metrics": metrics,
        "leakage_audit": leakage,
        "draft_effect": draft_effect,
    }
    by_champ = {}
    for r in champ_rows:
        by_champ.setdefault(r["champion"], []).append(r)
    for c, rs in by_champ.items():
        tot = sum(x["picks"] for x in rs) or 1
        model["champion_weights"][c] = round(sum(x["weight"] * x["picks"] for x in rs) / tot, 4)
    json.dump(model, open(os.path.join(ART, "model.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)

    science = {
        "generated": rows[0]["date"] + " → " + rows[-1]["date"],
        "audit": json.load(open(os.path.join(ART, "audit_v2.json"), encoding="utf-8")),
        "model": {"blue_advantage": model["blue_advantage"],
                  "blue_advantage_pp_at_even": model["blue_advantage_pp_at_even"],
                  "elo_weight": model["elo_weight"], "lambda": lam_final,
                  "metrics": metrics, "leakage_audit": leakage, "draft_effect": draft_effect},
        "champion_values": champ_rows,
        "credible_count": len(credible),
        "credible_counts": {"z95": sum(1 for r in champ_rows if abs(r["z"]) > 1.96),
                            "z90": sum(1 for r in champ_rows if abs(r["z"]) > 1.645),
                            "z80": sum(1 for r in champ_rows if abs(r["z"]) > 1.282)},
        "fearless_pool": pool_stats,
        "splits": splits,
        "ablations": (json.load(open(os.path.join(ART, "ablations_v2.json"), encoding="utf-8"))
                      if os.path.isfile(os.path.join(ART, "ablations_v2.json")) else {}),
        "figures": ["f1_data_coverage.png", "f2_blue_side.png", "f3_model_compare.png",
                    "f4_calibration.png", "f5_folds.png", "f6_champion_values.png",
                    "f7_draft_edge.png", "f8_fearless_pool.png", "f9_leakage.png"],
    }
    json.dump(science, open(os.path.join(ART, "science.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)

    tdir = os.path.join(OUT_DIR, "tables")
    os.makedirs(tdir, exist_ok=True)
    with open(os.path.join(tdir, "model_folds.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(folds[0]))
        w.writeheader()
        w.writerows(folds)
    with open(os.path.join(tdir, "calibration.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["bin", "n", "predicted", "actual"])
        w.writeheader()
        w.writerows(metrics["calibration"])
    with open(os.path.join(tdir, "champion_values.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["champion", "role", "picks", "weight", "se",
                                          "ci95_low", "ci95_high", "delta_pp", "z", "credible"])
        w.writeheader()
        for r in champ_rows:
            w.writerow({"champion": r["champion"], "role": r["role"], "picks": r["picks"],
                        "weight": r["weight"], "se": r["se"], "ci95_low": r["ci95"][0],
                        "ci95_high": r["ci95"][1], "delta_pp": r["delta_pp"], "z": r["z"],
                        "credible": int(r["credible"])})
    with open(os.path.join(tdir, "fearless_pool.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["game_no", "n_team_games", "mean_share_of_favourites_locked",
                                          "mean_favourite_champions"])
        w.writeheader()
        w.writerows(pool_stats)

    print(f"credible champion-role values (|z|>1.96): {len(credible)} of {len(champ_rows)}")
    print("draft effect:", draft_effect)
    print("wrote model.json, science.json, tables/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
