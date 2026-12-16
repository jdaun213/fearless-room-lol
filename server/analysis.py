"""Draft analysis core: scouting reports, ban/pick recommendations, win probability.

Standard library only. All numbers come from data/artifacts, which
scripts/build_features.py produced from real 2026 pro games.
"""
from __future__ import annotations

import json
import math
import os
import sqlite3

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ART = os.path.join(ROOT, "data", "artifacts")
DB = os.path.join(ROOT, "data", "draft.sqlite")
ROLES = ["Top", "Jungle", "Mid", "Bot", "Support"]


class DraftData:
    def __init__(self, art_dir: str = ART, db_path: str = DB):
        self.meta = json.load(open(os.path.join(art_dir, "meta.json"), encoding="utf-8"))
        self.teams = json.load(open(os.path.join(art_dir, "teams.json"), encoding="utf-8"))["teams"]
        self.champ_doc = json.load(open(os.path.join(art_dir, "champions.json"), encoding="utf-8"))
        self.champions = self.champ_doc["champions"]
        self.champ_by_name = {c["champion"]: c for c in self.champions}
        self.model = json.load(open(os.path.join(art_dir, "model.json"), encoding="utf-8"))
        science_path = os.path.join(art_dir, "science.json")
        self.science = (json.load(open(science_path, encoding="utf-8"))
                        if os.path.isfile(science_path) else {})
        self.db_path = db_path
        self._lower = {name.lower(): name for name in self.teams}

    # ------------------------------------------------------------- helpers --
    def resolve(self, name: str | None) -> str | None:
        if not name:
            return None
        if name in self.teams:
            return name
        return self._lower.get(name.lower())

    def team(self, name: str) -> dict:
        key = self.resolve(name)
        if not key:
            raise KeyError(name)
        return self.teams[key]

    def connection(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.db_path)
        con.row_factory = sqlite3.Row
        return con

    def team_list(self) -> list[dict]:
        out = []
        for t in self.teams.values():
            out.append({"team": t["team"], "league": t["league"], "games": t["games"],
                        "win_rate": t["win_rate"], "elo": t["elo"],
                        "last_game": t["last_game"], "games_available": t["games"]})
        out.sort(key=lambda t: (-t["games"], t["team"]))
        return out

    # -------------------------------------------------------------- history --
    def h2h(self, a: str, b: str, limit_games: int = 12) -> dict:
        con = self.connection()
        rows = con.execute(
            "SELECT * FROM games WHERE (team1=? AND team2=?) OR (team1=? AND team2=?) "
            "ORDER BY date_utc DESC LIMIT ?", (a, b, b, a, limit_games)).fetchall()
        series = {}
        for r in rows:
            s = series.setdefault(r["series_id"], {"series_id": r["series_id"],
                                                   "date": r["date_utc"], "patch": r["patch"],
                                                   "a_wins": 0, "b_wins": 0, "games": 0})
            s["games"] += 1
            if r["winner"] == a:
                s["a_wins"] += 1
            else:
                s["b_wins"] += 1
        con.close()
        return {"a": a, "b": b,
                "series": sorted(series.values(), key=lambda s: s["date"] or "", reverse=True),
                "games": len(rows),
                "a_game_wins": sum(1 for r in rows if r["winner"] == a),
                "b_game_wins": sum(1 for r in rows if r["winner"] == b)}

    def last_series(self, name: str, n: int = 6) -> list[dict]:
        con = self.connection()
        rows = con.execute(
            "SELECT series_id, MAX(date_utc) d, MAX(patch) patch, COUNT(*) games FROM games "
            "WHERE team1=? OR team2=? GROUP BY series_id ORDER BY d DESC LIMIT ?",
            (name, name, n)).fetchall()
        out = []
        for r in rows:
            gs = con.execute("SELECT winner, team1, team2 FROM games WHERE series_id=?",
                             (r["series_id"],)).fetchall()
            wins = sum(1 for g in gs if g["winner"] == name)
            opp = None
            for g in gs:
                opp = g["team2"] if g["team1"] == name else g["team1"]
            out.append({"series_id": r["series_id"], "date": r["d"], "patch": r["patch"],
                        "games": r["games"], "wins": wins, "losses": len(gs) - wins,
                        "opponent": opp})
        con.close()
        return out

    # -------------------------------------------------------------- scouting --
    def insights(self, team_name: str, vs: str | None = None) -> list[dict]:
        t = self.team(team_name)
        opp = self.team(vs) if vs else None
        base = t["win_rate"]
        out = []
        n_games = t["games"]

        # 1. highest-value comfort champions (what the opponent can steal / we must ban)
        comfort = []
        for role in ROLES:
            for c in t["pools"][role]:
                if c["picks"] < 4:
                    continue
                lift = c["win_rate"] - base
                comfort.append({**c, "role": role, "lift": round(lift, 3)})
        comfort.sort(key=lambda c: (-(c["share"] * 0.6 + max(0, c["lift"])), -c["picks"]))
        for c in comfort[:3]:
            out.append({
                "kind": "comfort",
                "title": f"{c['champion']} is their {c['role']} comfort pick",
                "body": (f"{c['picks']} picks ({int(round(c['share'] * 100))}% of their {c['role']} picks), "
                         f"{c['wins']}-{c['picks'] - c['wins']} with it — {_pct(c['win_rate'])} win rate vs "
                         f"{_pct(base)} overall ({_signed(c['lift'])} pts)."),
                "evidence": {"champion": c["champion"], "role": c["role"], "picks": c["picks"],
                             "share": c["share"], "win_rate": c["win_rate"], "lift": c["lift"]},
            })

        # 2. what opponents spend bans on against them
        if t["ban_targets"]:
            top = t["ban_targets"][:3]
            names = ", ".join(f"{b['champion']} ({int(round(b['rate'] * 100))}%)" for b in top)
            out.append({
                "kind": "ban_targets",
                "title": "What opponents ban against them",
                "body": (f"Across {n_games} games, opposition bans are concentrated on {names}. "
                         "These are the champions rivals already treat as their win conditions."),
                "evidence": {"targets": top, "games": n_games},
            })

        # 3. fearless depletion
        depth = t["pool_depth"]
        thin = sorted(depth["viable"].items(), key=lambda kv: kv[1])[:2]
        thin_txt = ", ".join(f"{r} ({v} repeated picks)" for r, v in thin)
        out.append({
            "kind": "depletion",
            "title": "Fearless Draft pool pressure",
            "body": (f"Unique champions used: " +
                     ", ".join(f"{r} {depth['unique'][r]}" for r in ROLES) +
                     f". Thinnest repeated-pick pools: {thin_txt}. "
                     f"In a game 4 they need a 4th distinct champion in every role, so their "
                     f"{thin[0][0]} pool is the first place a fearless series bites."),
            "evidence": {"pool_depth": depth},
        })

        # 4. fearless behaviour by game number
        fs = [f for f in t["fearless"] if f["games"] >= 3]
        if len(fs) >= 2:
            g1 = fs[0]
            late = [f for f in fs if f["game_no"] >= 3]
            late_wr = None
            late_n = sum(f["games"] for f in late)
            if late_n:
                late_wr = round(sum((f["win_rate"] or 0) * f["games"] for f in late) / late_n, 3)
            out.append({
                "kind": "fearless_shift",
                "title": "How the series shifts for them",
                "body": (f"Game 1 win rate {_pct(g1['win_rate'])} (n={g1['games']}); "
                         f"games 3+ win rate {_pct(late_wr)} (n={late_n}). "
                         f"They introduce {g1['avg_new_champions']} new champions per game 1 vs "
                         f"{fs[-1]['avg_new_champions']} by game {fs[-1]['game_no']}."),
                "evidence": {"by_game": fs},
            })

        # 5. side preference
        blue, red = t["blue"], t["red"]
        if blue["games"] >= 5 and red["games"] >= 5:
            better = "blue" if (blue["win_rate"] or 0) > (red["win_rate"] or 0) else "red"
            out.append({
                "kind": "side",
                "title": f"Their better side is {better}",
                "body": (f"Blue {_pct(blue['win_rate'])} over {blue['games']} games, "
                         f"red {_pct(red['win_rate'])} over {red['games']}. "
                         "Side choice changes both their comfort picks and their first-ban pattern."),
                "evidence": {"blue": blue, "red": red},
            })

        # 6. first bans they make
        if t["bans_made"]:
            fb = sorted(t["bans_made"], key=lambda b: -b["first_ban"])[:3]
            out.append({
                "kind": "their_bans",
                "title": "Their own ban priorities",
                "body": ("They spend bans on " + ", ".join(
                    f"{b['champion']} ({b['first_ban']} first bans, {b['n']} total)"
                    for b in fb if b["first_ban"] > 0) + "."),
                "evidence": {"bans": fb},
            })

        # 7. head to head
        if opp:
            h = self.h2h(t["team"], opp["team"], limit_games=20)
            if h["games"]:
                out.append({
                    "kind": "h2h",
                    "title": f"Head-to-head vs {opp['team']}",
                    "body": (f"{h['a_game_wins']}-{h['b_game_wins']} in games across "
                             f"{len(h['series'])} series in this dataset. "
                             f"Latest: {h['series'][0]['date'][:10] if h['series'] else 'n/a'}."),
                    "evidence": h,
                })
        return out

    # ------------------------------------------------------- recommendations --
    def ban_candidates(self, opponent: str, used: set[str], limit: int = 8) -> list[dict]:
        t = self.team(opponent)
        base = t["win_rate"]
        ban_rate = {b["champion"]: b["rate"] for b in t["ban_targets"]}
        viable = t["pool_depth"]["viable"]
        out = []
        for role in ROLES:
            thin_role = viable.get(role, 0) <= 4
            for c in t["pools"][role]:
                if c["champion"] in used or c["picks"] < 2:
                    continue
                lift = c["win_rate"] - base
                score = (0.55 * c["share"] + 0.9 * max(0.0, lift) + 0.12 * min(c["flex_roles"], 3)
                         + 0.25 * ban_rate.get(c["champion"], 0.0)
                         + (0.10 if thin_role else 0.0))
                reasons = [
                    f"{int(round(c['share'] * 100))}% of their {role} picks (n={c['picks']})",
                    f"{c['wins']}-{c['picks'] - c['wins']} with it ({_pct(c['win_rate'])}, {_signed(lift)} pts vs their {_pct(base)})",
                ]
                if ban_rate.get(c["champion"]):
                    reasons.append(f"opponents already ban it vs them {int(round(ban_rate[c['champion']] * 100))}% of games")
                if c["flex_roles"] >= 2:
                    reasons.append(f"flex across {c['flex_roles']} roles")
                if thin_role:
                    reasons.append(f"their {role} pool is thin ({viable.get(role, 0)} repeated picks)")
                out.append({"champion": c["champion"], "role": role, "score": round(score, 4),
                            "n": c["picks"], "share": c["share"], "win_rate": c["win_rate"],
                            "lift": round(lift, 3), "flex": c["flex_roles"], "reasons": reasons})
        out.sort(key=lambda c: -c["score"])
        # keep one entry per champion (best role)
        seen, dedup = set(), []
        for c in out:
            if c["champion"] in seen:
                continue
            seen.add(c["champion"])
            dedup.append(c)
        return dedup[:limit]

    def pick_candidates(self, our_team: str, used: set[str], limit: int = 8) -> list[dict]:
        t = self.team(our_team)
        base = t["win_rate"]
        out = []
        for role in ROLES:
            for c in t["pools"][role]:
                if c["champion"] in used or c["picks"] < 2:
                    continue
                meta = self.champ_by_name.get(c["champion"], {})
                contest = meta.get("contest_rate", 0.0)
                lift = c["win_rate"] - base
                score = (0.5 * c["share"] + 0.8 * max(0.0, lift) + 0.3 * contest
                         + 0.12 * min(c["flex_roles"], 3))
                reasons = [f"{int(round(c['share'] * 100))}% of our {role} picks (n={c['picks']})",
                           f"{_pct(c['win_rate'])} with it ({_signed(lift)} pts vs our {_pct(base)})"]
                if contest:
                    reasons.append(f"contested in {int(round(contest * 100))}% of pro games (meta strength)")
                if c["flex_roles"] >= 2:
                    reasons.append(f"flex across {c['flex_roles']} roles")
                out.append({"champion": c["champion"], "role": role, "score": round(score, 4),
                            "n": c["picks"], "share": c["share"], "win_rate": c["win_rate"],
                            "lift": round(lift, 3), "flex": c["flex_roles"],
                            "contest_rate": contest, "reasons": reasons})
        out.sort(key=lambda c: -c["score"])
        seen, dedup = set(), []
        for c in out:
            if c["champion"] in seen:
                continue
            seen.add(c["champion"])
            dedup.append(c)
        return dedup[:limit]

    # ------------------------------------------------------------- win prob --
    def win_probability(self, our_team: str, opp_team: str, our_picks: list[str],
                        opp_picks: list[str], our_side: str = "blue") -> dict:
        ours, opp = self.team(our_team), self.team(opp_team)
        m = self.model
        blue, red = (ours, opp) if our_side == "blue" else (opp, ours)
        elo_diff = (blue["elo"] - red["elo"]) / 400.0
        # the blue-slot advantage is fitted as b0 in v2; older files kept it in
        # intercept + side_weight, so accept both layouts
        blue_adv = m.get("blue_advantage", m.get("intercept", 0.0) + m.get("side_weight", 0.0))
        weights = m["champion_weights"]
        blue_picks, red_picks = (our_picks, opp_picks) if our_side == "blue" else (opp_picks, our_picks)
        detail = []
        champ_sum = 0.0
        for c in blue_picks:
            w = weights.get(c, 0.0)
            champ_sum += w
            detail.append({"champion": c, "side": our_side if blue is ours else "opp", "value": w})
        for c in red_picks:
            w = weights.get(c, 0.0)
            champ_sum -= w
            detail.append({"champion": c, "side": "opp" if blue is ours else our_side, "value": -w})
        z_prior = m["elo_weight"] * elo_diff + blue_adv
        z_full = z_prior + champ_sum
        p_blue = 1 / (1 + math.exp(-z_full))
        p_blue_prior = 1 / (1 + math.exp(-z_prior))
        p_our = p_blue if our_side == "blue" else 1 - p_blue
        p_our_prior = p_blue_prior if our_side == "blue" else 1 - p_blue_prior
        return {
            "prob": round(p_our, 4),
            "prior": round(p_our_prior, 4),
            "delta": round(p_our - p_our_prior, 4),
            "components": sorted(detail, key=lambda d: -abs(d["value"]))[:8],
            "elo": {"ours": ours["elo"], "opp": opp["elo"]},
            "note": "prior = team strength only; delta = what the draft so far added",
        }


def _pct(x: float | None) -> str:
    if x is None:
        return "n/a"
    return f"{x * 100:.0f}%"


def _signed(x: float) -> str:
    return f"{x * 100:+.0f}"
