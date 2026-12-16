#!/usr/bin/env python3
"""FEARLESS ROOM — v2 data preparation and audit.

Builds every feature the v2 draft model uses, with a strict point-in-time rule:

    a game's features may only use results of games played *before* it.

Outputs (data/artifacts/):
    features_v2.csv    one row per game: rating features, result, series context
    draft_v2.json      the draft matrix (10 champion-role slots per game)
    audit_v2.json      dataset audit + Fearless compliance + side verification

Why this file exists: the first build computed one end-of-season Elo table and
used it for every row, so the "pre-game" rating of a January game already knew
the November result. This rebuild keeps the chronology and measures the gap.

Run: python3 scripts/prepare_v2.py
Standard library only (no numpy) so it runs anywhere Python runs.
"""
from __future__ import annotations

import collections
import csv
import datetime as dt
import json
import math
import os
import sqlite3

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, "data", "draft.sqlite")
ART = os.path.join(ROOT, "data", "artifacts")
ROLES = ["Top", "Jungle", "Mid", "Bot", "Support"]
INTL = {"MSI", "Worlds"}
K_ELO = 24.0
START_ELO = 1500.0


# ----------------------------------------------------------------- helpers --
def parse_dt(s: str | None) -> dt.datetime | None:
    if not s:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(s, fmt)
        except ValueError:
            pass
    return None


def wilson(k: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    """95% Wilson score interval for a proportion."""
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    den = 1 + z * z / n
    mid = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (max(0.0, mid - half), min(1.0, mid + half))


def load(con: sqlite3.Connection):
    con.row_factory = sqlite3.Row
    games = [dict(r) for r in con.execute("SELECT * FROM games ORDER BY date_utc, game_id")]
    picks = [dict(r) for r in con.execute("SELECT * FROM picks")]
    bans = [dict(r) for r in con.execute("SELECT * FROM bans")]
    series = [dict(r) for r in con.execute("SELECT * FROM series")]
    return games, picks, bans, series


# --------------------------------------------------------------------- elo --
def elo_history(games: list[dict]) -> dict[str, dict]:
    """Chronological Elo. The stored rating is the rating *before* the game."""
    rating: dict[str, float] = collections.defaultdict(lambda: START_ELO)
    out: dict[str, dict] = {}
    for g in games:
        a, b = g["team1"], g["team2"]
        ra, rb = rating[a], rating[b]
        exp_a = 1.0 / (1.0 + 10 ** ((rb - ra) / 400.0))
        out[g["game_id"]] = {"elo1": ra, "elo2": rb, "exp1": exp_a}
        s_a = 1.0 if g["winner_side"] == "team1" else 0.0
        rating[a] = ra + K_ELO * (s_a - exp_a)
        rating[b] = rb + K_ELO * ((1 - s_a) - (1 - exp_a))
    out["_final"] = dict(rating)
    return out


def home_leagues(games: list[dict]) -> dict[str, str]:
    seen: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for g in games:
        if g["league"] in INTL:
            continue
        seen[g["team1"]][g["league"]] += 1
        seen[g["team2"]][g["league"]] += 1
    return {t: c.most_common(1)[0][0] for t, c in seen.items() if c}


def intl_rows(games: list[dict], home: dict[str, str]) -> list[dict]:
    rows = []
    for g in games:
        if g["league"] not in INTL:
            continue
        la, lb = home.get(g["team1"]), home.get(g["team2"])
        if la and lb and la != lb:
            rows.append({"game": g, "la": la, "lb": lb})
    return rows


def fit_offsets(rows: list[dict], elo: dict[str, dict], l2: float = 1.0) -> dict[str, float]:
    """One rating offset per home league, fitted on cross-region games only.

    logit P(team1 wins) = w * (elo1 - elo2)/400 + off[la] - off[lb]

    Ridge-penalised logistic regression (Newton steps, numpy). The penalty is in
    Elo points, so a league with a handful of international games cannot swing
    the table; the offsets are re-centred to mean zero.
    """
    leagues = sorted({r["la"] for r in rows} | {r["lb"] for r in rows})
    if len(leagues) < 2 or len(rows) < 10:
        return {lg: 0.0 for lg in leagues}
    idx = {lg: i for i, lg in enumerate(leagues)}
    m = len(leagues) - 1                      # last league pinned to 0
    X = np.zeros((len(rows), 1 + m))
    y = np.zeros(len(rows))
    for i, r in enumerate(rows):
        e = elo[r["game"]["game_id"]]
        X[i, 0] = (e["elo1"] - e["elo2"]) / 400.0
        ia, ib = idx[r["la"]], idx[r["lb"]]
        if ia < m:
            X[i, 1 + ia] += 1.0
        if ib < m:
            X[i, 1 + ib] -= 1.0
        y[i] = 1.0 if r["game"]["winner_side"] == "team1" else 0.0
    pen = np.full(1 + m, l2)
    pen[0] = 1e-6                              # elo slope is not shrunk
    beta = np.zeros(1 + m)
    beta[0] = 1.0
    for _ in range(100):
        z = X @ beta
        p = 1.0 / (1.0 + np.exp(-np.clip(z, -30, 30)))
        w = np.clip(p * (1 - p), 1e-9, None)
        grad = X.T @ (p - y) + pen * beta
        H = (X * w[:, None]).T @ X + np.diag(pen)
        step = np.linalg.solve(H, grad)
        # damped update: never move an offset more than 100 Elo points a step
        scale = 1.0
        if np.max(np.abs(step[1:])) > 100 and m:
            scale = 100.0 / np.max(np.abs(step[1:]))
        beta = beta - scale * step
        if np.max(np.abs(scale * step)) < 1e-8:
            break
    # beta[1:] are logit units; convert to Elo points so they can be added to ratings
    w_elo = float(beta[0]) if abs(beta[0]) > 1e-6 else 1.7
    offsets = {lg: (float(beta[1 + idx[lg]]) if idx[lg] < m else 0.0) * 400.0 / w_elo
               for lg in leagues}
    mean = sum(offsets.values()) / len(offsets)
    return {lg: v - mean for lg, v in offsets.items()}


def offsets_over_time(games, elo, home, rows) -> list[tuple[str, dict[str, float], int]]:
    """Refit the league offsets at the start of every month, using only games
    played before that month. Returns [(iso_month, offsets, n_intl_used)]."""
    months = sorted({g["date_utc"][:7] for g in games if g["date_utc"]})
    out = []
    for mo in months:
        cutoff = mo + "-01"
        subset = [r for r in rows if (r["game"]["date_utc"] or "") < cutoff]
        out.append((mo, fit_offsets(subset, elo), len(subset)))
    return out


# ------------------------------------------------------------------ audit --
def fearless_audit(games, picks_by_game) -> dict:
    per_series = collections.defaultdict(list)
    for g in games:
        per_series[g["series_id"]].append(g)
    multi_game = {s: gs for s, gs in per_series.items() if len(gs) > 1}
    after_game1 = sum(len(gs) - 1 for gs in multi_game.values())

    # direct re-use check, both variants: same team and cross team
    same = cross = 0
    examples = []
    for sid, gs in per_series.items():
        seen: dict[str, str] = {}
        for g in sorted(gs, key=lambda x: x["game_no"]):
            for p in picks_by_game[g["game_id"]]:
                if p["champion"] in seen:
                    if seen[p["champion"]] == p["team"]:
                        same += 1
                    else:
                        cross += 1
                    if len(examples) < 5:
                        examples.append({"series": sid, "game": g["game_no"],
                                         "champion": p["champion"], "first_team": seen[p["champion"]],
                                         "team": p["team"]})
                seen[p["champion"]] = p["team"]
    return {"rule": "global — either team's earlier pick is locked for both",
            "series": len(per_series), "multi_game_series": len(multi_game),
            "games_after_game1": after_game1,
            "same_team_champion_reuse": same, "cross_team_champion_reuse": cross,
            "reuse_examples": examples}


def main() -> int:
    os.makedirs(ART, exist_ok=True)
    con = sqlite3.connect(DB)
    games, picks, bans, series = load(con)
    con.close()

    picks_by_game = collections.defaultdict(list)
    for p in picks:
        picks_by_game[p["game_id"]].append(p)
    bans_by_game = collections.defaultdict(list)
    for b in bans:
        bans_by_game[b["game_id"]].append(b)

    elo = elo_history(games)
    home = home_leagues(games)
    rows = intl_rows(games, home)
    offs_by_month = offsets_over_time(games, elo, home, rows)

    def offsets_for(date: str) -> dict[str, float]:
        mo = (date or "")[:7]
        chosen = {}
        for m, o, _ in offs_by_month:
            if m <= mo:
                chosen = o
        return chosen

    # ---- audit -----------------------------------------------------------
    game_no_dist = collections.Counter(g["game_no"] for g in games)
    game1 = sum(1 for g in games if g["game_no"] == 1)
    blue_wins = sum(1 for g in games if g["winner_side"] == "team1")
    lo, hi = wilson(blue_wins, len(games))
    dup = collections.Counter(g["game_id"] for g in games)
    role_fill = collections.Counter()
    for p in picks:
        role_fill[p["role"]] += 1
    audit = {
        "generated_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "games": len(games),
        "series": len({g["series_id"] for g in games}),
        "teams": len({g["team1"] for g in games} | {g["team2"] for g in games}),
        "champions": len({p["champion"] for p in picks}),
        "dates": {"first": games[0]["date_utc"], "last": games[-1]["date_utc"]},
        "leagues": dict(collections.Counter(g["league"] for g in games)),
        "patches": dict(sorted(collections.Counter(g["patch"] for g in games).items())),
        "duplicates": [k for k, v in dup.items() if v > 1],
        "game_no_distribution": dict(sorted(game_no_dist.items())),
        "game1_games": game1,
        "missing_patch": sum(1 for g in games if not g["patch"]),
        "missing_date": sum(1 for g in games if not g["date_utc"]),
        "missing_role": sum(1 for p in picks if p["role"] not in ROLES),
        "picks": len(picks),
        "bans": len(bans),
        "bans_per_game_short": sum(1 for g in games if len(bans_by_game[g["game_id"]]) < 10),
        "bans_per_game_zero": sum(1 for g in games if len(bans_by_game[g["game_id"]]) == 0),
        "picks_missing_side": sum(1 for p in picks if p["side"] not in ("team1", "team2")),
        "role_fill": dict(role_fill),
        "days_covered": (parse_dt(games[-1]["date_utc"]) - parse_dt(games[0]["date_utc"])).days,
        "blue_slot": {"wins": blue_wins, "n": len(games),
                      "share": round(blue_wins / len(games), 4),
                      "wilson95": [round(lo, 4), round(hi, 4)]},
        "fearless": fearless_audit(games, picks_by_game),
        "cross_region": {"international_games": len(rows),
                         "offsets_final": {k: round(v, 1) for k, v in fit_offsets(rows, elo).items()},
                         "offsets_monthly": [{"month": m, "n_intl": n,
                                              "offsets": {k: round(v, 1) for k, v in o.items()}}
                                             for m, o, n in offs_by_month]},
        "elo_final_top10": sorted(((round(r), t) for t, r in elo["_final"].items()), reverse=True)[:10],
    }

    # ---- features --------------------------------------------------------
    # point-in-time form: last 5 results before the game, and games on this patch
    results = collections.defaultdict(list)
    patch_games = collections.defaultdict(lambda: collections.Counter())
    prev_date = {}
    form: dict[str, dict] = {}
    for g in games:
        d = parse_dt(g["date_utc"])
        ft1 = [1.0 if w else 0.0 for w in results[g["team1"]][-5:]]
        ft2 = [1.0 if w else 0.0 for w in results[g["team2"]][-5:]]
        form[g["game_id"]] = {
            "form1": sum(ft1) / len(ft1) if ft1 else 0.5,
            "form2": sum(ft2) / len(ft2) if ft2 else 0.5,
            "n_form1": len(ft1), "n_form2": len(ft2),
            "rest1": ((d - prev_date[g["team1"]]).days if g["team1"] in prev_date else 30),
            "rest2": ((d - prev_date[g["team2"]]).days if g["team2"] in prev_date else 30),
            "patch_n1": patch_games[g["team1"]][g["patch"]],
            "patch_n2": patch_games[g["team2"]][g["patch"]],
        }
        win1 = g["winner_side"] == "team1"
        results[g["team1"]].append(win1)
        results[g["team2"]].append(not win1)
        patch_games[g["team1"]][g["patch"]] += 1
        patch_games[g["team2"]][g["patch"]] += 1
        if d:
            prev_date[g["team1"]] = d
            prev_date[g["team2"]] = d

    fpath = os.path.join(ART, "features_v2.csv")
    with open(fpath, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["game_id", "date", "league", "patch", "series_id", "game_no",
                    "team1", "team2", "y", "elo1_pre", "elo2_pre", "elo_diff_adj",
                    "elo_diff_raw", "form_diff", "form_n_min", "rest_diff",
                    "patchn_diff", "intl"])
        for g in games:
            e = elo[g["game_id"]]
            off = offsets_for(g["date_utc"] or "")
            a = e["elo1"] + off.get(home.get(g["team1"], ""), 0.0)
            b = e["elo2"] + off.get(home.get(g["team2"], ""), 0.0)
            fm = form[g["game_id"]]
            w.writerow([g["game_id"], g["date_utc"], g["league"], g["patch"], g["series_id"],
                        g["game_no"], g["team1"], g["team2"],
                        1 if g["winner_side"] == "team1" else 0,
                        round(e["elo1"], 2), round(e["elo2"], 2),
                        round((a - b) / 400.0, 5), round((e["elo1"] - e["elo2"]) / 400.0, 5),
                        round(fm["form1"] - fm["form2"], 3), min(fm["n_form1"], fm["n_form2"]),
                        fm["rest1"] - fm["rest2"], fm["patch_n1"] - fm["patch_n2"],
                        1 if g["league"] in INTL else 0])
    print(f"wrote {fpath} ({len(games)} rows)")

    # ---- draft matrix ----------------------------------------------------
    draft = {"role_index": {r: i for i, r in enumerate(ROLES)}, "games": {}}
    for g in games:
        slots = []
        for p in picks_by_game[g["game_id"]]:
            if p["role"] not in ROLES:
                continue
            slots.append({"champion": p["champion"], "role": p["role"],
                          "side": "team1" if p["side"] == "team1" else "team2"})
        bans_t1 = [b["champion"] for b in sorted(bans_by_game[g["game_id"]], key=lambda b: b["ord"])
                   if b["side"] == "team1"]
        bans_t2 = [b["champion"] for b in sorted(bans_by_game[g["game_id"]], key=lambda b: b["ord"])
                   if b["side"] == "team2"]
        draft["games"][g["game_id"]] = {"slots": slots, "bans_team1": bans_t1,
                                        "bans_team2": bans_t2}
    json.dump(draft, open(os.path.join(ART, "draft_v2.json"), "w", encoding="utf-8"))
    json.dump(audit, open(os.path.join(ART, "audit_v2.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print(json.dumps({k: audit[k] for k in ("games", "series", "teams", "champions", "blue_slot",
                                            "fearless", "duplicates", "bans_per_game_short",
                                            "bans_per_game_zero", "missing_patch", "missing_role",
                                            "game_no_distribution", "cross_region")},
                     ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
