#!/usr/bin/env python3
"""FEARLESS ROOM — local draft war-room server.

    python3 server/app.py            # http://127.0.0.1:8752
    python3 server/app.py --port 9000

Standard library only: no pip install, no build step, no API keys, no network.
The JSON artifacts and SQLite database are shipped with the repository.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from analysis import ROLES, DraftData  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, "web")
DATA = DraftData()

MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml", ".json": "application/json",
        ".png": "image/png", ".ico": "image/x-icon"}


class Handler(BaseHTTPRequestHandler):
    server_version = "FearlessRoom/1.0"

    # ------------------------------------------------------------------ util --
    def _json(self, payload, code: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _file(self, path: str) -> None:
        if not os.path.isfile(path):
            self._json({"error": "not found", "path": path}, 404)
            return
        ext = os.path.splitext(path)[1].lower()
        body = open(path, "rb").read()
        self.send_response(200)
        self.send_header("Content-Type", MIME.get(ext, "application/octet-stream"))
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):  # quieter console
        if "--verbose" in sys.argv:
            super().log_message(fmt, *args)

    # ------------------------------------------------------------------ GET --
    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        q = urllib.parse.parse_qs(parsed.query)

        if path == "/api/meta":
            self._json({**DATA.meta, "model_metrics": DATA.model["metrics"],
                        "roles": ROLES})
            return
        if path == "/api/teams":
            self._json({"teams": DATA.team_list()})
            return
        if path == "/api/science":
            self._json(DATA.science)
            return
        if path == "/api/champions":
            self._json(DATA.champ_doc)
            return
        if path.startswith("/api/team/"):
            name = path[len("/api/team/"):]
            try:
                team = DATA.team(name)
            except KeyError:
                self._json({"error": "unknown team", "team": name}, 404)
                return
            self._json({"team": team, "recent_series": DATA.last_series(team["team"])})
            return
        if path == "/api/report":
            team, vs = (q.get("team") or [""])[0], (q.get("vs") or [None])[0]
            try:
                prof = DATA.team(team)
            except KeyError:
                self._json({"error": "unknown team", "team": team}, 404)
                return
            opp = None
            if vs:
                try:
                    opp = DATA.team(vs)
                except KeyError:
                    self._json({"error": "unknown opponent", "vs": vs}, 404)
                    return
            self._json({
                "team": prof,
                "opponent": opp,
                "insights": DATA.insights(prof["team"], opp["team"] if opp else None),
                "ban_plan": DATA.ban_candidates(opp["team"] if opp else prof["team"],
                                                used=set(), limit=8),
                "recent_series": DATA.last_series(prof["team"]),
                "h2h": DATA.h2h(prof["team"], opp["team"]) if opp else None,
            })
            return
        if path == "/api/h2h":
            a, b = (q.get("a") or [""])[0], (q.get("b") or [""])[0]
            self._json(DATA.h2h(a, b))
            return
        if path in ("/", "/index.html"):
            self._file(os.path.join(WEB, "index.html"))
            return
        # static
        rel = path.lstrip("/")
        target = os.path.normpath(os.path.join(WEB, rel))
        if not target.startswith(WEB):
            self._json({"error": "forbidden"}, 403)
            return
        self._file(target)

    # ----------------------------------------------------------------- POST --
    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self._json({"error": "invalid json"}, 400)
            return

        if parsed.path == "/api/draft":
            our = payload.get("our_team")
            opp = payload.get("opp_team")
            try:
                ours, theirs = DATA.team(our), DATA.team(opp)
            except KeyError:
                self._json({"error": "unknown team"}, 400)
                return
            our_picks = [c for c in payload.get("our_picks", []) if c]
            opp_picks = [c for c in payload.get("opp_picks", []) if c]
            used = set(our_picks) | set(opp_picks) | set(payload.get("bans", []))
            phase = payload.get("phase", "ban")
            prob = DATA.win_probability(ours["team"], theirs["team"], our_picks, opp_picks,
                                        payload.get("our_side", "blue"))
            if phase == "ban":
                recs = DATA.ban_candidates(theirs["team"], used)
                recs_alt = DATA.pick_candidates(ours["team"], used, limit=5)
            else:
                recs = DATA.pick_candidates(ours["team"], used)
                recs_alt = DATA.ban_candidates(theirs["team"], used, limit=5)
            self._json({"winprob": prob, "recommendations": recs, "secondary": recs_alt,
                        "phase": phase, "used": sorted(used),
                        "opponent": theirs["team"], "our_team": ours["team"]})
            return
        if parsed.path == "/api/plan/export":
            self._json({"plan": payload, "generated_by": "FEARLESS ROOM",
                        "data_through": DATA.meta.get("data_through")})
            return
        self._json({"error": "not found"}, 404)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8752)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()
    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"FEARLESS ROOM on http://{args.host}:{args.port}  "
          f"({DATA.meta['games']} games through {DATA.meta['data_through']})")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nbye")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
