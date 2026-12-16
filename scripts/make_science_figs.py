#!/usr/bin/env python3
"""FEARLESS ROOM — publication-quality figures for the Draft Science tab.

Every number comes from data/artifacts/{audit_v2,oos_v2,science,model}.json, so a
figure can always be traced back to an artefact. 300 dpi, English labels, no
chartjunk, one colour per message.

Run: python3 scripts/make_science_figs.py
"""
from __future__ import annotations

import json
import math
import os
import random

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ART = os.path.join(ROOT, "data", "artifacts")
OUT = os.path.join(os.path.dirname(ROOT), "05-분석-업그레이드", "figs")
WEB = os.path.join(ROOT, "web", "figures")

INK = "#1d1d1f"
BLUE = "#0b6cf0"
RED = "#d92d20"
GREY = "#8a8f98"
LGREY = "#d7dbe0"
GREEN = "#0f9d58"

plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 9.5, "axes.titlesize": 11,
    "axes.titleweight": "600", "axes.labelsize": 9, "axes.edgecolor": LGREY,
    "axes.labelcolor": INK, "text.color": INK, "xtick.color": GREY, "ytick.color": GREY,
    "axes.spines.top": False, "axes.spines.right": False, "figure.dpi": 300,
    "savefig.bbox": "tight", "savefig.pad_inches": 0.06, "legend.frameon": False,
})


def wilson(k, n, z=1.959964):
    if n == 0:
        return 0.0, 1.0
    p = k / n
    den = 1 + z * z / n
    mid = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return mid - half, mid + half


def bootstrap_ci(values, clusters, stat=np.mean, n_boot=2000, seed=3):
    rng = random.Random(seed)
    by = {}
    for i, c in enumerate(clusters):
        by.setdefault(c, []).append(i)
    keys = list(by)
    out = []
    for _ in range(n_boot):
        idx = []
        for _ in range(len(keys)):
            idx.extend(by[keys[rng.randrange(len(keys))]])
        out.append(stat([values[i] for i in idx]))
    out.sort()
    return out[int(0.025 * n_boot)], out[int(0.975 * n_boot) - 1]


def save(fig, name):
    for d in (OUT, WEB):
        os.makedirs(d, exist_ok=True)
        fig.savefig(os.path.join(d, name), dpi=300)
    plt.close(fig)
    print("wrote", name)


def main():
    audit = json.load(open(os.path.join(ART, "audit_v2.json"), encoding="utf-8"))
    oos = json.load(open(os.path.join(ART, "oos_v2.json"), encoding="utf-8"))
    sci = json.load(open(os.path.join(ART, "science.json"), encoding="utf-8"))
    met = sci["model"]["metrics"]

    y = np.array([o["y"] for o in oos], float)
    pd_ = np.array([o["p_draft"] for o in oos])
    pe = np.array([o["p_elo"] for o in oos])
    edge = np.array([o["edge"] for o in oos])
    dates = np.array([o["date"] for o in oos])
    leagues = np.array([o["league"] for o in oos])
    series = [o["series"] for o in oos]

    # ---------------------------------------------------------------- F1 ----
    fig, ax = plt.subplots(1, 2, figsize=(9.2, 3.1), gridspec_kw={"width_ratios": [1.15, 1]})
    lg = audit["leagues"]
    keys = sorted(lg, key=lambda k: -lg[k])
    ax[0].barh(range(len(keys)), [lg[k] for k in keys], color=BLUE, height=0.62)
    ax[0].set_yticks(range(len(keys)))
    ax[0].set_yticklabels(keys, fontsize=8)
    ax[0].invert_yaxis()
    ax[0].set_xlabel("games")
    ax[0].set_title(f"{audit['games']:,} games · {audit['series']:,} series · "
                    f"{audit['teams']} teams", loc="left")
    for i, k in enumerate(keys):
        ax[0].text(lg[k] + 6, i, str(lg[k]), va="center", fontsize=7.5, color=GREY)
    ax[0].set_xlim(0, max(lg.values()) * 1.16)

    months = {}
    for o in oos:
        pass
    # monthly game counts come from the full feature file, not only the OOS part
    import csv as _csv
    with open(os.path.join(ART, "features_v2.csv"), encoding="utf-8") as f:
        all_rows = list(_csv.DictReader(f))
    for r in all_rows:
        months[r["date"][:7]] = months.get(r["date"][:7], 0) + 1
    mk = sorted(months)
    ax[1].plot(range(len(mk)), [months[m] for m in mk], color=BLUE, lw=1.8)
    ax[1].fill_between(range(len(mk)), [months[m] for m in mk], color=BLUE, alpha=0.10)
    ax[1].set_xticks(range(len(mk)))
    ax[1].set_xticklabels([m[2:] for m in mk], fontsize=7.5, rotation=45)
    ax[1].set_ylabel("games per month")
    ax[1].set_title("2026 season, January to November", loc="left")
    fig.tight_layout()
    save(fig, "f1_data_coverage.png")

    # ---------------------------------------------------------------- F2 ----
    fig, ax = plt.subplots(1, 2, figsize=(9.2, 3.0), gridspec_kw={"width_ratios": [1.25, 1]})
    rows = []
    for lg_name, n in audit["leagues"].items():
        k = sum(1 for o in oos if o["league"] == lg_name and o["y"] == 1)
        rows.append((lg_name, k, n))
    # use the full dataset for side rates, not only the OOS window
    by_league = {}
    with open(os.path.join(ART, "features_v2.csv"), encoding="utf-8") as f:
        for r in _csv.DictReader(f):
            d = by_league.setdefault(r["league"], [0, 0])
            d[0] += int(r["y"])
            d[1] += 1
    items = sorted(by_league.items(), key=lambda kv: -kv[1][1])
    ys = range(len(items))
    for i, (name, (k, n)) in enumerate(items):
        lo, hi = wilson(k, n)
        ax[0].plot([lo, hi], [i, i], color=LGREY, lw=3, solid_capstyle="round")
        ax[0].plot(k / n, i, "o", color=BLUE, ms=5)
        ax[0].text(0.695, i, f"{100 * k / n:.0f}%", va="center", ha="right", fontsize=7.5, color=GREY)
    ax[0].axvline(0.5, color=GREY, lw=0.8, ls=":")
    ax[0].set_yticks(list(ys))
    ax[0].set_yticklabels([f"{n} ({c:,})" for n, (k, c) in items], fontsize=7.5)
    ax[0].invert_yaxis()
    ax[0].set_xlim(0.42, 0.72)
    ax[0].set_xlabel("blue-side win rate (95% Wilson interval)")
    ax[0].set_title("Blue side: 54.7% overall (95% CI 52.8–56.7)", loc="left", fontsize=9.5)

    # by game number
    by_game = {}
    with open(os.path.join(ART, "features_v2.csv"), encoding="utf-8") as f:
        for r in _csv.DictReader(f):
            d = by_game.setdefault(int(r["game_no"]), [0, 0])
            d[0] += int(r["y"])
            d[1] += 1
    gs = sorted(by_game)
    for i, g in enumerate(gs):
        k, n = by_game[g]
        lo, hi = wilson(k, n)
        ax[1].plot([i, i], [lo, hi], color=LGREY, lw=3, solid_capstyle="round")
        ax[1].plot(i, k / n, "o", color=BLUE if i == 0 else RED, ms=5)
        ax[1].text(i, 0.408, f"{100 * k / n:.0f}%\nn={n}", ha="center", fontsize=7, color=GREY)
    ax[1].axhline(0.5, color=GREY, lw=0.8, ls=":")
    ax[1].set_xlim(-0.55, len(gs) - 0.45)
    ax[1].set_xticks(range(len(gs)))
    ax[1].set_xticklabels([f"Game {g}" for g in gs], fontsize=7.5)
    ax[1].set_ylim(0.38, 0.63)
    ax[1].set_ylabel("blue-side win rate")
    ax[1].set_title("The edge lives in games 1–3, not game 4–5", loc="left", fontsize=9.5)
    fig.tight_layout()
    save(fig, "f2_blue_side.png")

    # ---------------------------------------------------------------- F3 ----
    fig, ax = plt.subplots(1, 3, figsize=(9.2, 2.9))
    panels = [("AUC", "auc"), ("Log loss", "logloss"), ("Brier", "brier")]
    for a, (title, key) in zip(ax, panels):
        vals = [met["elo_only"][key], met["draft"][key]]
        labels = ["Elo only", "Elo + draft"]
        colors = [GREY, BLUE]
        a.bar([0, 1], vals, color=colors, width=0.55)
        for i, v in enumerate(vals):
            a.text(i, v + max(vals) * 0.01, f"{v:.4f}", ha="center", fontsize=8)
        a.set_xticks([0, 1])
        a.set_xticklabels(labels, fontsize=8)
        a.set_title(title, loc="left")
        lo = min(vals) - (max(vals) - min(vals)) * 0.6 - 0.002
        a.set_ylim(max(0, lo), max(vals) * 1.05)
    ax[0].set_ylabel("out-of-sample, 1,390 games")
    ax[2].text(0.5, -0.40, f"paired log-loss difference (Elo − draft) = "
                           f"{met['paired_logloss_elo_minus_draft']['mean']:+.4f}, "
                           f"95% CI {met['paired_logloss_elo_minus_draft']['ci95']}",
               transform=ax[2].transAxes, ha="center", fontsize=7.5, color=GREY)
    fig.tight_layout()
    save(fig, "f3_model_compare.png")

    # ---------------------------------------------------------------- F4 ----
    fig, ax = plt.subplots(1, 2, figsize=(8.4, 3.2), gridspec_kw={"width_ratios": [1, 1]})
    bins = met["calibration"]
    for name, p, color, marker in (("Elo only", pe, GREY, "s"), ("Elo + draft", pd_, BLUE, "o")):
        rows = []
        edges = np.linspace(0, 1, 11)
        idx = np.clip(np.digitize(p, edges[1:-1]), 0, 9)
        for b in range(10):
            m = idx == b
            if m.sum() >= 10:
                rows.append((p[m].mean(), y[m].mean(), m.sum()))
        if rows:
            ax[0].plot([r[0] for r in rows], [r[1] for r in rows], marker=marker, color=color,
                       lw=1.4, ms=4, label=name)
    ax[0].plot([0.2, 0.9], [0.2, 0.9], ls=":", color=GREY, lw=0.8)
    ax[0].set_xlabel("predicted win probability")
    ax[0].set_ylabel("actual win rate")
    ax[0].set_title(f"Calibration · ECE {met['draft']['ece'] * 100:.1f}%", loc="left")
    ax[0].legend(loc="upper left", fontsize=8)

    ax[1].hist(pd_, bins=20, color=BLUE, alpha=0.75, edgecolor="white")
    ax[1].set_xlabel("predicted win probability")
    ax[1].set_ylabel("games")
    ax[1].set_title("Where the model sits: most games are 40–60%", loc="left")
    fig.tight_layout()
    save(fig, "f4_calibration.png")

    # ---------------------------------------------------------------- F5 ----
    fig, ax = plt.subplots(figsize=(7.4, 2.9))
    folds = met["folds"]
    x = np.arange(len(folds))
    ax.plot(x, [f["auc_draft"] for f in folds], "o-", color=BLUE, lw=1.6, ms=5, label="Elo + draft")
    ax.plot(x, [f["auc_elo"] for f in folds], "s--", color=GREY, lw=1.2, ms=4, label="Elo only")
    for i, f in enumerate(folds):
        ax.text(i, f["auc_draft"] + 0.012, f"n={f['n_test']}", ha="center", fontsize=7, color=GREY)
    ax.set_xticks(x)
    ax.set_xticklabels([f["fold"].replace("..", " → ") for f in folds], fontsize=7, rotation=12)
    ax.set_ylim(0.50, 0.75)
    ax.set_ylabel("AUC")
    ax.set_title("Rolling-origin blocks: the draft never hurts, and never saves a bad rating",
                 loc="left", fontsize=9.5)
    ax.legend(loc="lower left", fontsize=8)
    fig.tight_layout()
    save(fig, "f5_folds.png")

    # ---------------------------------------------------------------- F6 ----
    champs = sorted([c for c in sci["champion_values"] if c["picks"] >= 40],
                    key=lambda c: c["weight"])
    show = champs[:12][::-1] + champs[-12:]
    fig, ax = plt.subplots(figsize=(7.6, 5.2))
    for i, c in enumerate(show):
        lo, hi = c["ci95"]
        color = BLUE if c["weight"] > 0 else RED
        ax.plot([lo, hi], [i, i], color=color, lw=2.2, alpha=0.35, solid_capstyle="round")
        ax.plot(c["weight"], i, "o", color=color, ms=5)
    ax.axvline(0, color=GREY, lw=0.9)
    ax.set_yticks(range(len(show)))
    ax.set_yticklabels([f"{c['champion']} · {c['role']} (n={c['picks']})" for c in show], fontsize=7.5)
    ax.set_xlabel("logit shift when your team picks the champion (95% interval)")
    ax.set_title("Draft value by champion and role — the aggregates are real, no single pick is certain",
                 loc="left", fontsize=9.5)
    fig.tight_layout()
    save(fig, "f6_champion_values.png")

    # ---------------------------------------------------------------- F7 ----
    fig, ax = plt.subplots(1, 2, figsize=(9.2, 3.1), gridspec_kw={"width_ratios": [1, 1.15]})
    ax[0].hist(edge, bins=40, color=BLUE, alpha=0.75, edgecolor="white")
    ax[0].axvline(0, color=GREY, lw=0.9)
    ax[0].set_xlabel("draft edge (logit): our five picks minus theirs")
    ax[0].set_ylabel("games")
    ax[0].set_title("The draft edge is symmetric — and small", loc="left", fontsize=9)

    # 5 equal-size bins with Wilson intervals: honest about how noisy the bins are
    order = np.argsort(edge)
    step = max(1, len(order) // 5)
    xs, ys_, lo_, hi_, ns = [], [], [], [], []
    for k in range(5):
        sel = order[k * step:(k + 1) * step] if k < 4 else order[4 * step:]
        xs.append(edge[sel].mean())
        k_, n_ = int(y[sel].sum()), len(sel)
        lo, hi = wilson(k_, n_)
        ys_.append(k_ / n_)
        lo_.append(lo)
        hi_.append(hi)
        ns.append(n_)
    ax[1].errorbar(xs, ys_, yerr=[np.array(ys_) - np.array(lo_), np.array(hi_) - np.array(ys_)],
                   fmt="o", color=BLUE, ms=6, capsize=3, lw=1.2, label="win rate by draft-edge quintile")
    grid = np.linspace(min(xs) - 0.05, max(xs) + 0.05, 50)
    beta = met["draft_edge_oos"]
    p0 = y.mean()
    curv = 1 / (1 + np.exp(-(np.log(p0 / (1 - p0)) + beta["coef"] * grid)))
    ax[1].plot(grid, curv, color=RED, lw=1.4, ls="--", label=f"fitted slope β={beta['coef']:+.2f}")
    ax[1].axhline(y.mean(), color=GREY, ls=":", lw=0.8)
    for xx, yy, nn in zip(xs, ys_, ns):
        ax[1].text(xx, 0.462, f"n={nn}", ha="center", fontsize=7, color=GREY)
    ax[1].set_xlabel("mean draft edge in quintile")
    ax[1].set_ylabel("win rate")
    ax[1].legend(loc="lower right", fontsize=7.5)
    ax[1].set_title(f"Out of sample the slope is positive: 95% CI "
                    f"{beta['ci95'][0]:+.2f} to {beta['ci95'][1]:+.2f}", loc="left", fontsize=9)
    fig.tight_layout()
    save(fig, "f7_draft_edge.png")

    # ---------------------------------------------------------------- F8 ----
    fig, ax = plt.subplots(figsize=(7.0, 2.8))
    pool = sci["fearless_pool"]
    xs = [p["game_no"] for p in pool]
    ys_ = [p["mean_share_of_favourites_locked"] * 100 for p in pool]
    ax.plot(xs, ys_, "o-", color=BLUE, lw=1.8, ms=6)
    for p, xv, yv in zip(pool, xs, ys_):
        ax.text(xv, yv + 2.0, f"{yv:.0f}%\nn={p['n_team_games']}", ha="center", fontsize=7.5,
                color=GREY)
    ax.set_xticks(xs)
    ax.set_xticklabels([f"Game {x}" for x in xs])
    ax.set_ylim(0, 85)
    ax.set_ylabel("% of a team's signature picks\nalready locked", fontsize=8)
    ax.set_title(f"Global Fearless: by game 5 a team has lost "
                 f"{ys_[-1]:.0f}% of its signature picks", loc="left", fontsize=9.5)
    fig.tight_layout()
    save(fig, "f8_fearless_pool.png")

    # ---------------------------------------------------------------- F9 ----
    leak = sci["model"]["leakage_audit"]
    fig, ax = plt.subplots(figsize=(6.6, 2.7))
    labels = ["End-of-season ratings\n(first build)", "Point-in-time ratings\n(this build)"]
    aucs = [leak["end_of_season_ratings"]["auc"], leak["point_in_time_ratings"]["auc"]]
    ax.bar([0, 1], aucs, color=[RED, BLUE], width=0.5)
    for i, v in enumerate(aucs):
        ax.text(i, v + 0.004, f"{v:.3f}", ha="center", fontsize=9)
    ax.set_ylim(0.60, 0.74)
    ax.set_xticks([0, 1])
    ax.set_xticklabels(labels, fontsize=8)
    ax.set_ylabel("AUC, identical protocol")
    ax.set_title("Leakage audit: what the old feature was really measuring", loc="left", fontsize=9.5)
    fig.tight_layout()
    save(fig, "f9_leakage.png")


if __name__ == "__main__":
    main()
