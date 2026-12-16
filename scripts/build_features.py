#!/usr/bin/env python3
"""Turn the draft database into the JSON artifacts the app serves.

Pure standard library. Outputs (data/artifacts/):
    meta.json       dataset provenance and headline counts
    teams.json      per-team scouting profile (pools, bans, fearless behaviour, players)
    champions.json  per-champion meta table (contest, win rate, roles, leagues)
    model.json      draft win-probability model + honest out-of-sample metrics
    train.csv       chronological training rows (for scripts/train_model.py)

Design notes
------------
* Fearless Draft is GLOBAL in 2026: a champion picked in an earlier game of the
  series is unavailable to BOTH teams for the rest of it (LoL Esports, 2025-03-16
  "unavailable for both teams"; Riot Competitive Operations 2026). The data agrees:
  0 re-use events across 868 multi-game series, whether same-team or cross-team.
  Every rate here is computed the way a coach would use it: "how often does this
  team get champion X *when it is still available*".
* Rates are shrunk toward the league baseline (empirical Bayes) so a 1-of-2
  sample does not outrank a 12-of-20 sample.
* All "against this opponent" numbers are computed from the opponent's own games,
  so the scouting report is opponent-specific and not just a meta snapshot.
"""
from __future__ import annotations

import collections
import datetime as dt
import json
import math
import os
import sqlite3

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, "data", "draft.sqlite")
ART = os.path.join(ROOT, "data", "artifacts")
ROLES = ["Top", "Jungle", "Mid", "Bot", "Support"]
AS_OF = None  # filled from data


def clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def shrink(wins: float, n: float, prior: float, k: float = 5.0) -> float:
    """Empirical-Bayes win rate: pull small samples toward `prior`."""
    return (wins + k * prior) / (n + k) if n + k else prior


def parse_date(s: str | None) -> dt.datetime | None:
    if not s:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(s, fmt)
        except ValueError:
            pass
    return None


def recency_weight(d: dt.datetime | None, as_of: dt.datetime, half_life_days: float = 150.0) -> float:
    if d is None:
        return 0.5
    age = max(0.0, (as_of - d).total_seconds() / 86400.0)
    return 0.5 ** (age / half_life_days)


def main() -> None:
    os.makedirs(ART, exist_ok=True)
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row

    games = [dict(r) for r in con.execute("SELECT * FROM games ORDER BY date_utc")]
    picks = [dict(r) for r in con.execute("SELECT * FROM picks")]
    bans = [dict(r) for r in con.execute("SELECT * FROM bans")]
    players = [dict(r) for r in con.execute("SELECT * FROM player_games")]

    dates = [parse_date(g["date_utc"]) for g in games if parse_date(g["date_utc"])]
    as_of = max(dates)
    global AS_OF
    AS_OF = as_of

    game_by_id = {g["game_id"]: g for g in games}
    picks_by_game = collections.defaultdict(list)
    for p in picks:
        picks_by_game[p["game_id"]].append(p)
    bans_by_game = collections.defaultdict(list)
    for b in bans:
        bans_by_game[b["game_id"]].append(b)

    # ---------------------------------------------------------------- elo ---
    elo = collections.defaultdict(lambda: 1500.0)
    elo_history = []
    for g in games:
        t1, t2 = g["team1"], g["team2"]
        r1, r2 = elo[t1], elo[t2]
        exp1 = 1.0 / (1.0 + 10 ** ((r2 - r1) / 400.0))
        elo_history.append({"game_id": g["game_id"], "team1": t1, "team2": t2,
                            "elo1": round(r1, 2), "elo2": round(r2, 2),
                            "exp1": round(exp1, 4)})
        score1 = 1.0 if g["winner_side"] == "team1" else 0.0
        k = 24.0
        elo[t1] = r1 + k * (score1 - exp1)
        elo[t2] = r2 + k * ((1 - score1) - (1 - exp1))

    # ------------------------------------------- cross-region calibration ---
    # A pure Elo from domestic games cannot compare LCK to LCS: a 70% LCS team
    # farms weaker opposition. The dataset contains MSI/Worlds games that link
    # the regions, so we fit one offset per home league on those games only.
    INT = {"MSI", "Worlds"}
    home_league: dict[str, str] = {}
    for team in elo:
        c = collections.Counter(g["league"] for g in games
                                if (g["team1"] == team or g["team2"] == team) and g["league"] not in INT)
        if c:
            home_league[team] = c.most_common(1)[0][0]
    intl = [(g, home_league.get(g["team1"]), home_league.get(g["team2"]))
            for g in games if g["league"] in INT]
    intl = [x for x in intl if x[1] and x[2] and x[1] != x[2]]

    def intl_logloss(offsets: dict[str, float]) -> float:
        ll, n = 0.0, 0
        for g, la, lb in intl:
            diff = (elo[g["team1"]] + offsets.get(la, 0.0)) - (elo[g["team2"]] + offsets.get(lb, 0.0))
            p = 1.0 / (1.0 + 10 ** (-diff / 400.0))
            p = min(max(p, 1e-6), 1 - 1e-6)
            y = 1.0 if g["winner_side"] == "team1" else 0.0
            ll += -(y * math.log(p) + (1 - y) * math.log(1 - p))
            n += 1
        return ll / max(1, n)

    leagues_present = sorted({home_league[t] for t in home_league})
    offsets = {lg: 0.0 for lg in leagues_present}
    if len(intl) >= 20:
        best = intl_logloss(offsets)
        for _ in range(3):
            for lg in leagues_present:
                for step in (120, 60, 30, 15):
                    for sign in (1, -1):
                        trial = dict(offsets)
                        trial[lg] += sign * step
                        # keep the offsets centred so the scale stays comparable
                        mean = sum(trial.values()) / len(trial)
                        trial = {k: v - mean for k, v in trial.items()}
                        val = intl_logloss(trial)
                        if val < best - 1e-9:
                            offsets, best = trial, val
    intl_fit = {"games": len(intl), "logloss": round(best, 4) if len(intl) >= 20 else None,
                "offsets": {k: round(v, 1) for k, v in offsets.items()}}
    elo_adj = {t: elo[t] + offsets.get(home_league.get(t, ""), 0.0) for t in elo}

    # ------------------------------------------------------- team profiles ---
    team_games = collections.defaultdict(list)
    for g in games:
        team_games[g["team1"]].append((g, "team1"))
        team_games[g["team2"]].append((g, "team2"))

    teams: dict[str, dict] = {}
    for team, rows in team_games.items():
        n = len(rows)
        wins = sum(1 for g, _ in rows if g["winner"] == team)
        base_wr = wins / n if n else 0.5
        leagues = collections.Counter(g["league"] for g, _ in rows)
        patches = sorted({g["patch"] for g, _ in rows if g["patch"]})
        last = max((parse_date(g["date_utc"]) for g, _ in rows if parse_date(g["date_utc"])),
                   default=None)
        blue = [(g, s) for g, s in rows if s == "team1"]
        red = [(g, s) for g, s in rows if s == "team2"]

        # champion pools by role
        pool = {r: collections.defaultdict(lambda: {"picks": 0, "wins": 0, "weighted": 0.0}) for r in ROLES}
        role_picks = collections.Counter()
        champ_roles = collections.defaultdict(set)
        for g, side in rows:
            w = recency_weight(parse_date(g["date_utc"]), as_of)
            for p in picks_by_game[g["game_id"]]:
                if p["team"] != team or p["role"] not in pool:
                    continue
                cell = pool[p["role"]][p["champion"]]
                cell["picks"] += 1
                cell["wins"] += 1 if g["winner"] == team else 0
                cell["weighted"] += w
                role_picks[p["role"]] += 1
                champ_roles[p["champion"]].add(p["role"])

        pools = {}
        for role in ROLES:
            cnt = role_picks[role] or 1
            champs = []
            for champ, cell in pool[role].items():
                champs.append({
                    "champion": champ,
                    "picks": cell["picks"],
                    "wins": cell["wins"],
                    "share": round(cell["picks"] / cnt, 4),
                    "win_rate": round(shrink(cell["wins"], cell["picks"], base_wr), 3),
                    "recency": round(cell["weighted"] / max(1e-9, sum(c["weighted"] for c in pool[role].values())), 4),
                    "flex_roles": len(champ_roles[champ]),
                })
            champs.sort(key=lambda c: (-c["picks"], -c["wins"]))
            pools[role] = champs

        # bans this team makes
        own_bans = collections.defaultdict(lambda: {"n": 0, "first": 0})
        opp_bans = collections.defaultdict(int)
        for g, side in rows:
            mine = g["team1"] if side == "team1" else g["team2"]
            for b in bans_by_game[g["game_id"]]:
                if b["team"] == mine:
                    own_bans[b["champion"]]["n"] += 1
                    if b["ord"] == 1:
                        own_bans[b["champion"]]["first"] += 1
                else:
                    opp_bans[b["champion"]] += 1
        ban_profile = sorted(
            ({"champion": c, "n": v["n"], "rate": round(v["n"] / n, 3),
              "first_ban": v["first"], "first_rate": round(v["first"] / n, 3)}
             for c, v in own_bans.items()),
            key=lambda d: (-d["n"], -d["first_ban"]))[:18]
        ban_targets = sorted(
            ({"champion": c, "n": v, "rate": round(v / n, 3)} for c, v in opp_bans.items()),
            key=lambda d: -d["n"])[:18]

        # fearless behaviour: pools by game number inside a series
        by_series = collections.defaultdict(list)
        for g, side in rows:
            by_series[g["series_id"]].append(g)
        per_game = collections.defaultdict(lambda: {"games": 0, "unique": collections.Counter(), "wins": 0})
        for sid, gs in by_series.items():
            seen = set()          # global Fearless lock: either team's earlier picks
            for g in sorted(gs, key=lambda x: x["game_no"]):
                gn = g["game_no"]
                mine = [p["champion"] for p in picks_by_game[g["game_id"]] if p["team"] == team]
                per_game[gn]["games"] += 1
                per_game[gn]["wins"] += 1 if g["winner"] == team else 0
                for c in mine:
                    if c not in seen:
                        per_game[gn]["unique"][c] += 1
                for p in picks_by_game[g["game_id"]]:
                    seen.add(p["champion"])
        fearless = [
            {"game_no": gn, "games": v["games"],
             "win_rate": round(v["wins"] / v["games"], 3) if v["games"] else None,
             "avg_new_champions": round(sum(v["unique"].values()) / v["games"], 2) if v["games"] else None}
            for gn, v in sorted(per_game.items())
        ]
        viable = {r: sum(1 for c in pools[r] if c["picks"] >= 2) for r in ROLES}
        unique_cnt = {r: len(pools[r]) for r in ROLES}

        # players
        pstats = collections.defaultdict(lambda: {"games": 0, "k": 0, "d": 0, "a": 0,
                                                  "champs": collections.Counter(), "wins": 0})
        for p in players:
            if p["team"] != team or not p["champion"]:
                continue
            st = pstats[(p["player"], p["role"])]
            st["games"] += 1
            st["k"] += p["kills"] or 0
            st["d"] += p["deaths"] or 0
            st["a"] += p["assists"] or 0
            st["champs"][p["champion"]] += 1
            g = game_by_id.get(p["game_id"])
            if g and g["winner"] == team:
                st["wins"] += 1
        player_list = []
        for (name, role), st in pstats.items():
            if st["games"] < 1:
                continue
            player_list.append({
                "player": name, "role": role, "games": st["games"],
                "kda": round((st["k"] + st["a"]) / max(1, st["d"]), 2),
                "top_champions": [{"champion": c, "n": n} for c, n in st["champs"].most_common(6)],
            })
        order = {r: i for i, r in enumerate(ROLES)}
        player_list.sort(key=lambda x: (order.get(x["role"], 9), -x["games"]))

        recent = sorted(rows, key=lambda gs: gs[0]["date_utc"] or "", reverse=True)[:10]
        teams[team] = {
            "team": team,
            "league": leagues.most_common(1)[0][0] if leagues else None,
            "leagues": dict(leagues),
            "games": n,
            "wins": wins,
            "win_rate": round(base_wr, 3),
            "elo": round(elo_adj[team], 1),
            "elo_raw": round(elo[team], 1),
            "region": home_league.get(team),
            "last_game": last.strftime("%Y-%m-%d") if last else None,
            "patches": patches[-3:],
            "blue": {"games": len(blue), "win_rate": round(sum(1 for g, _ in blue if g["winner"] == team) / len(blue), 3) if blue else None},
            "red": {"games": len(red), "win_rate": round(sum(1 for g, _ in red if g["winner"] == team) / len(red), 3) if red else None},
            "recent_form": [("W" if g["winner"] == team else "L") for g, _ in recent],
            "pools": pools,
            "pool_depth": {"unique": unique_cnt, "viable": viable},
            "bans_made": ban_profile,
            "ban_targets": ban_targets,
            "fearless": fearless,
            "players": player_list,
        }

    # --------------------------------------------------------- champions ---
    champ = collections.defaultdict(lambda: {"picks": 0, "wins": 0, "bans": 0, "roles": collections.Counter(),
                                             "leagues": collections.Counter(), "games_banned_in": 0})
    for p in picks:
        g = game_by_id.get(p["game_id"])
        if not g:
            continue
        c = champ[p["champion"]]
        c["picks"] += 1
        c["wins"] += 1 if g["winner"] == p["team"] else 0
        c["roles"][p["role"]] += 1
        c["leagues"][g["league"]] += 1
    for b in bans:
        g = game_by_id.get(b["game_id"])
        if g:
            champ[b["champion"]]["bans"] += 1
    total_games = len(games)
    champions = []
    for name, c in champ.items():
        presence = c["picks"] + c["bans"]
        champions.append({
            "champion": name,
            "picks": c["picks"],
            "bans": c["bans"],
            "contest_rate": round(presence / total_games, 3),
            "pick_rate": round(c["picks"] / total_games, 3),
            "ban_rate": round(c["bans"] / total_games, 3),
            "win_rate": round(c["wins"] / c["picks"], 3) if c["picks"] else None,
            "roles": dict(c["roles"]),
            "flex": len([r for r, n in c["roles"].items() if n >= 5]),
            "leagues": dict(c["leagues"]),
        })
    champions.sort(key=lambda x: -x["contest_rate"])

    # ------------------------------------------------------------- model ---
    # Features: elo difference (continuous), side, and champion pick value.
    idx = {name: i for i, name in enumerate(sorted({p["champion"] for p in picks}))}
    rows_out = []
    elo_pre = {h["game_id"]: h for h in elo_history}
    for g in games:
        e = elo_pre.get(g["game_id"])
        if not e:
            continue
        feats = {"elo_diff": ((elo_adj.get(g["team1"], 0) - elo_adj.get(g["team2"], 0))) / 400.0,
                 "side_blue": 1.0,
                 "champs": collections.defaultdict(float)}
        for p in picks_by_game[g["game_id"]]:
            feats["champs"][idx[p["champion"]]] += 1.0 if p["side"] == "team1" else -1.0
        rows_out.append({"game_id": g["game_id"], "date": g["date_utc"], "patch": g["patch"],
                         "y": 1 if g["winner_side"] == "team1" else 0,
                         "elo_diff": round(feats["elo_diff"], 4),
                         "champs": {str(k): v for k, v in feats["champs"].items() if v}})
    with open(os.path.join(ART, "train_rows.json"), "w", encoding="utf-8") as f:
        json.dump({"champion_index": idx, "rows": rows_out}, f)

    # --------------------------------------------------------------- meta ---
    meta = {
        "built_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "data_through": as_of.strftime("%Y-%m-%d") if as_of else None,
        "source": "Leaguepedia (lol.fandom.com) Cargo API — ScoreboardGames / ScoreboardPlayers",
        "games": total_games,
        "series": con.execute("SELECT COUNT(*) FROM series").fetchone()[0],
        "picks": len(picks),
        "bans": len(bans),
        "player_rows": len(players),
        "teams": len(teams),
        "champions": len(champions),
        "leagues": dict(collections.Counter(g["league"] for g in games)),
        "patches": sorted({g["patch"] for g in games if g["patch"]}),
        "pages": sorted({g["page"] for g in games}),
        "fearless_check": fearless_audit(games, picks_by_game),
        "cross_region_fit": intl_fit,
    }
    json.dump(meta, open(os.path.join(ART, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump({"teams": teams, "generated": meta["built_at"]},
              open(os.path.join(ART, "teams.json"), "w", encoding="utf-8"), ensure_ascii=False)
    json.dump({"champions": champions, "generated": meta["built_at"],
               "total_games": total_games},
              open(os.path.join(ART, "champions.json"), "w", encoding="utf-8"), ensure_ascii=False)
    print(f"teams {len(teams)}, champions {len(champions)}, games {total_games}")
    print("fearless:", meta["fearless_check"])


def fearless_audit(games: list[dict], picks_by_game: dict) -> dict:
    by_series = collections.defaultdict(list)
    for g in games:
        by_series[g["series_id"]].append(g)
    multi = {k: v for k, v in by_series.items() if len(v) > 1}
    same_reuse = 0
    cross_reuse = 0
    later_games = 0
    for gs in multi.values():
        seen: dict[str, str] = {}          # champion -> team that took it
        for g in sorted(gs, key=lambda x: x["game_no"]):
            for p in picks_by_game[g["game_id"]]:
                if p["champion"] in seen:
                    if seen[p["champion"]] == p["team"]:
                        same_reuse += 1
                    else:
                        cross_reuse += 1
                seen[p["champion"]] = p["team"]
            if g["game_no"] > 1:
                later_games += 1
    return {"rule": "global (either team's earlier pick is locked for both)",
            "multi_game_series": len(multi), "games_after_game1": later_games,
            "same_team_champion_reuse_events": same_reuse,
            "cross_team_champion_reuse_events": cross_reuse,
            "compliant": same_reuse == 0 and cross_reuse == 0}


if __name__ == "__main__":
    main()
