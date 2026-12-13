#!/usr/bin/env python3
"""Fetch pro draft data for the 2026 season from Leaguepedia's public Cargo API.

The hackathon build ships the fetched JSON under data/raw/, so the app and the
judges never need network access. This script exists so the pipeline can be
re-run and extended (e.g. next patch) without hand-editing data.

Usage:
    python3 scripts/fetch_leaguepedia.py              # fetch anything missing
    python3 scripts/fetch_leaguepedia.py --refresh     # re-fetch every page

Cargo API docs: https://lol.fandom.com/wiki/Help:Cargo
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://lol.fandom.com/api.php"
UA = "FearlessRoom/1.0 (hackathon project; contact: wnstjd3992@naver.com)"
RAW = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "raw")

# 2026 tier-1 pages. Overseas pages and academy pages are deliberately excluded:
# the tool is for tier-1 draft prep, and mixing academy data would distort priors.
PAGES = [
    "LCK/2026 Season/Cup",
    "LCK/2026 Season/Rounds 1-2",
    "LCK/2026 Season/Road to MSI",
    "LCK/2026 Season/Rounds 3-4",
    "LCK/2026 Season/Season Play-In",
    "LCK/2026 Season/Season Playoffs",
    "LPL/2026 Season/Split 1",
    "LPL/2026 Season/Split 1 Playoffs",
    "LPL/2026 Season/Split 2",
    "LPL/2026 Season/Split 2 Playoffs",
    "LPL/2026 Season/Split 3",
    "LPL/2026 Season/Grand Finals",
    "LEC/2026 Season/Versus Season",
    "LEC/2026 Season/Spring Season",
    "LEC/2026 Season/Summer Season",
    "LCS/2026 Season/Lock-In",
    "LCS/2026 Season/Spring Season",
    "LCS/2026 Season/Summer Season",
    "LCP/2026 Season/Split 1",
    "LCP/2026 Season/Split 2",
    "LCP/2026 Season/Split 3",
    "CBLOL/2026 Season/Cup",
    "CBLOL/2026 Season/Split 1",
    "CBLOL/2026 Season/Split 2",
    "CBLOL/2026 Season/Split 3",
    "2026 Mid-Season Invitational",
    "2026 Season World Championship/Main Event",
    "2026 LoL KeSPA Cup",
    "2026 Demacia Cup Global Invitational",
    "2026 Asia Masters/Elite Invitational Tournament",
]

GAME_FIELDS = ",".join([
    "GameId", "Tournament", "OverviewPage", "Team1", "Team2", "Team1Bans", "Team2Bans",
    "Team1Picks", "Team2Picks", "Winner", "DateTime_UTC", "Patch", "Gamelength",
    "Team1Gold", "Team2Gold", "Team1Kills", "Team2Kills", "Team1Towers", "Team2Towers",
    "Team1Dragons", "Team2Dragons", "Team1Barons", "Team2Barons",
    "Team1Inhibitors", "Team2Inhibitors", "Team1Score", "Team2Score",
])

PLAYER_FIELDS = ",".join([
    "GameId", "Link", "Champion", "Team", "Role", "Kills", "Deaths", "Assists",
    "Gold", "CS", "TeamKills",
])


def cargo(tables: str, fields: str, where: str, limit: int = 500, offset: int = 0,
          retries: int = 6) -> list[dict]:
    params = {
        "action": "cargoquery", "format": "json", "tables": tables,
        "fields": fields, "where": where, "limit": str(limit), "offset": str(offset),
    }
    url = API + "?" + urllib.parse.urlencode(params)
    delay = 15.0
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=90) as r:
                payload = json.loads(r.read().decode("utf-8"))
            if "error" in payload:
                raise RuntimeError(payload["error"].get("info", "unknown cargo error"))
            return [row["title"] for row in payload.get("cargoquery", [])]
        except urllib.error.HTTPError as e:
            if e.code not in (429, 503, 502):
                raise
            print(f"  http {e.code}; sleeping {delay:.0f}s", file=sys.stderr)
        except Exception as e:  # rate limit / transient network
            print(f"  {type(e).__name__}: {e}; sleeping {delay:.0f}s", file=sys.stderr)
        time.sleep(delay)
        delay = min(delay * 1.6, 90.0)
    raise RuntimeError(f"cargo query kept failing: {where[:80]}")


def fetch_page(page: str, tables: str, fields: str) -> list[dict]:
    """Cargo caps a response at 500 rows; page through with offset until short."""
    rows: list[dict] = []
    offset = 0
    while True:
        batch = cargo(tables, fields, f"OverviewPage='{page}'", limit=500, offset=offset)
        rows.extend(batch)
        if len(batch) < 500:
            return rows
        offset += 500
        time.sleep(4)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--page", action="append", help="only this OverviewPage (repeatable)")
    args = ap.parse_args()
    os.makedirs(RAW, exist_ok=True)
    pages = args.page or PAGES
    total_games = 0
    for page in pages:
        slug = page.replace("/", "__")
        gpath = os.path.join(RAW, f"games__{slug}.json")
        ppath = os.path.join(RAW, f"players__{slug}.json")
        if os.path.exists(gpath) and not args.refresh:
            n = len(json.load(open(gpath, encoding="utf-8")))
            total_games += n
            print(f"skip {page} ({n} games cached)")
            continue
        print(f"fetch {page}")
        games = fetch_page(page, "ScoreboardGames", GAME_FIELDS)
        games = [g for g in games if g.get("GameId") and g.get("Team1Picks")]
        json.dump(games, open(gpath, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        time.sleep(4)
        players = fetch_page(page, "ScoreboardPlayers", PLAYER_FIELDS)
        json.dump(players, open(ppath, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        total_games += len(games)
        print(f"  {len(games)} games / {len(players)} player rows")
        time.sleep(4)
    print(f"done: {total_games} games across {len(pages)} pages")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
