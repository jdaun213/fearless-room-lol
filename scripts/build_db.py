#!/usr/bin/env python3
"""Build the SQLite draft database from the cached Leaguepedia JSON.

Input : data/raw/games__*.json, data/raw/players__*.json
Output: data/draft.sqlite

Everything is standard library only, so judges can rebuild the DB with
`python3 scripts/build_db.py` and no pip install.
"""
from __future__ import annotations

import glob
import json
import os
import re
import sqlite3

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw")
DB = os.path.join(ROOT, "data", "draft.sqlite")

ROLES = ["Top", "Jungle", "Mid", "Bot", "Support"]
ROLE_ALIASES = {"top": "Top", "jungle": "Jungle", "jng": "Jungle", "mid": "Mid",
                "bot": "Bot", "adc": "Bot", "support": "Support", "sup": "Support"}

SCHEMA = """
DROP TABLE IF EXISTS games;
DROP TABLE IF EXISTS picks;
DROP TABLE IF EXISTS bans;
DROP TABLE IF EXISTS player_games;
DROP TABLE IF EXISTS series;

CREATE TABLE games (
    game_id    TEXT PRIMARY KEY,
    series_id  TEXT NOT NULL,
    game_no    INTEGER NOT NULL,
    page       TEXT NOT NULL,
    tournament TEXT,
    league     TEXT,
    date_utc   TEXT,
    patch      TEXT,
    team1      TEXT NOT NULL,
    team2      TEXT NOT NULL,
    winner     TEXT NOT NULL,          -- team name
    winner_side TEXT NOT NULL,         -- 'team1' | 'team2'
    gamelength TEXT,
    team1_gold INTEGER, team2_gold INTEGER,
    team1_kills INTEGER, team2_kills INTEGER,
    team1_towers INTEGER, team2_towers INTEGER,
    team1_dragons INTEGER, team2_dragons INTEGER,
    team1_barons INTEGER, team2_barons INTEGER,
    team1_inhibs INTEGER, team2_inhibs INTEGER
);
CREATE TABLE picks (
    game_id  TEXT NOT NULL,
    side     TEXT NOT NULL,            -- 'team1' | 'team2'
    team     TEXT NOT NULL,
    role     TEXT,
    champion TEXT NOT NULL,
    ord      INTEGER
);
CREATE TABLE bans (
    game_id  TEXT NOT NULL,
    side     TEXT NOT NULL,
    team     TEXT NOT NULL,
    champion TEXT NOT NULL,
    ord      INTEGER
);
CREATE TABLE player_games (
    game_id  TEXT NOT NULL,
    team     TEXT NOT NULL,
    player   TEXT NOT NULL,
    champion TEXT,
    role     TEXT,
    kills INTEGER, deaths INTEGER, assists INTEGER,
    gold INTEGER, cs INTEGER, team_kills INTEGER
);
CREATE TABLE series (
    series_id  TEXT PRIMARY KEY,
    page       TEXT NOT NULL,
    tournament TEXT,
    team_a     TEXT NOT NULL,
    team_b     TEXT NOT NULL,
    games      INTEGER NOT NULL,
    date_utc   TEXT,
    patch      TEXT
);
CREATE INDEX idx_picks_game ON picks(game_id);
CREATE INDEX idx_bans_game ON bans(game_id);
CREATE INDEX idx_players_game ON player_games(game_id);
CREATE INDEX idx_games_series ON games(series_id);
"""


def league_of(page: str) -> str:
    p = page.upper()
    for key, name in (("LCK", "LCK"), ("LPL", "LPL"), ("LEC", "LEC"), ("LCS", "LCS"),
                      ("LCP", "LCP"), ("CBLOL", "CBLOL"), ("MID-SEASON", "MSI"),
                      ("WORLD CHAMPIONSHIP", "Worlds"), ("Kespa".upper(), "KeSPA"),
                      ("DEMACIA", "Demacia Cup"), ("ASIA MASTERS", "Asia Masters")):
        if key in p:
            return name
    return "Other"


def split_champs(value: str | None) -> list[str]:
    if not value:
        return []
    out = []
    for raw in value.split(","):
        name = raw.strip()
        # Leaguepedia writes a few champions with a trailing role hint, e.g. "K'Sante".
        if name:
            out.append(name)
    return out


def int_or_none(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def build() -> None:
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    if os.path.exists(DB):
        os.remove(DB)
    con = sqlite3.connect(DB)
    con.executescript(SCHEMA)

    seen: set[str] = set()
    n_games = 0
    for path in sorted(glob.glob(os.path.join(RAW, "games__*.json"))):
        for g in json.load(open(path, encoding="utf-8")):
            gid = g.get("GameId")
            if not gid or gid in seen:
                continue
            if not g.get("Team1Picks") or not g.get("Team2Picks"):
                continue
            seen.add(gid)
            page = g.get("OverviewPage") or ""
            series_id = gid.rsplit("_", 1)[0]
            try:
                game_no = int(gid.rsplit("_", 1)[1])
            except (IndexError, ValueError):
                continue
            winner = g.get("Team1") if str(g.get("Winner")) == "1" else g.get("Team2")
            if not winner:
                continue
            winner_side = "team1" if str(g.get("Winner")) == "1" else "team2"
            con.execute(
                "INSERT OR REPLACE INTO games VALUES (" + ",".join(["?"]*25) + ")",
                (gid, series_id, game_no, page, g.get("Tournament"), league_of(page),
                 g.get("DateTime UTC"), g.get("Patch"), g.get("Team1"), g.get("Team2"),
                 winner, winner_side, g.get("Gamelength"),
                 int_or_none(g.get("Team1Gold")), int_or_none(g.get("Team2Gold")),
                 int_or_none(g.get("Team1Kills")), int_or_none(g.get("Team2Kills")),
                 int_or_none(g.get("Team1Towers")), int_or_none(g.get("Team2Towers")),
                 int_or_none(g.get("Team1Dragons")), int_or_none(g.get("Team2Dragons")),
                 int_or_none(g.get("Team1Barons")), int_or_none(g.get("Team2Barons")),
                 int_or_none(g.get("Team1Inhibitors")), int_or_none(g.get("Team2Inhibitors"))),
            )
            for side, team, picks_key, bans_key in (
                ("team1", g.get("Team1"), "Team1Picks", "Team1Bans"),
                ("team2", g.get("Team2"), "Team2Picks", "Team2Bans"),
            ):
                for i, champ in enumerate(split_champs(g.get(picks_key))):
                    role = ROLES[i] if i < len(ROLES) else None
                    con.execute("INSERT INTO picks VALUES (?,?,?,?,?,?)",
                                (gid, side, team, role, champ, i + 1))
                for i, champ in enumerate(split_champs(g.get(bans_key))):
                    if champ in ("None", "TBD", "Unknown"):
                        continue  # Leaguepedia placeholder for "no ban"
                    con.execute("INSERT INTO bans VALUES (?,?,?,?,?)",
                                (gid, side, team, champ, i + 1))
            n_games += 1

    seen_p: set[tuple] = set()
    for path in sorted(glob.glob(os.path.join(RAW, "players__*.json"))):
        for p in json.load(open(path, encoding="utf-8")):
            gid, team, player = p.get("GameId"), p.get("Team"), p.get("Link")
            if not (gid and team and player) or gid not in seen:
                continue
            role = ROLE_ALIASES.get(str(p.get("Role", "")).strip().lower())
            key = (gid, team, player)
            if key in seen_p:
                continue
            seen_p.add(key)
            con.execute("INSERT INTO player_games VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (gid, team, player, p.get("Champion"), role,
                         int_or_none(p.get("Kills")), int_or_none(p.get("Deaths")),
                         int_or_none(p.get("Assists")), int_or_none(p.get("Gold")),
                         int_or_none(p.get("CS")), int_or_none(p.get("TeamKills"))))

    con.execute("""
        INSERT INTO series (series_id, page, tournament, team_a, team_b, games, date_utc, patch)
        SELECT series_id, page, MAX(tournament), MIN(team1), MIN(team2), COUNT(*),
               MIN(date_utc), MAX(patch)
        FROM (
            SELECT series_id, page, tournament, date_utc, patch,
                   CASE WHEN team1 < team2 THEN team1 ELSE team2 END AS team1,
                   CASE WHEN team1 < team2 THEN team2 ELSE team1 END AS team2
            FROM games
        ) GROUP BY series_id
    """)
    con.commit()
    counts = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
              for t in ("games", "picks", "bans", "player_games", "series")}
    con.close()
    print("built", DB)
    print(counts)


if __name__ == "__main__":
    build()
