# FEARLESS ROOM

**A draft war room that remembers every ban.**

FEARLESS ROOM is a pre-match preparation tool for a professional *League of Legends*
coaching staff. Feed it an opponent, and it answers the three questions a coach has
15 minutes before walking on stage:

1. **What does this team actually do?** — champion pools per role, ban priorities,
   side preference, recent form, head-to-head.
2. **What should we ban?** — a ranked ban plan where every line shows its evidence
   (picks, share, win-rate lift, flex, ban respect, pool pressure).
3. **What changes in game 3?** — a Fearless Draft series board that locks every
   champion a team has already picked, tracks the shrinking pool, and re-prices the
   draft win probability as the series goes on.

It ships with **2,466 real 2026 professional games** (LCK, LPL, LEC, LCS, LCP,
CBLOL, MSI, Worlds, KeSPA Cup, Demacia Cup, Asia Masters) and runs **offline**:
no API key, no account, no cloud service, no network at runtime.

---

## Run it

```bash
python3 server/app.py          # → http://127.0.0.1:8752
```

That is the whole install. Python 3.10+ standard library only.
(If you prefer an IDE: open the folder in **PyCharm** and run `server/app.py` —
`.idea/` run configurations are included.)

Optional — rebuild everything from scratch:

```bash
python3 scripts/fetch_leaguepedia.py     # refresh raw data (needs network)
python3 scripts/build_db.py              # → data/draft.sqlite
python3 scripts/build_features.py        # → data/artifacts/*.json
python3 scripts/train_model.py           # → data/artifacts/model.json (needs numpy)
python3 -m pytest tests/ -q              # or: python3 -m unittest
```

---

## What is on screen

| Tab | What it does |
|---|---|
| **War Room** | Pick your team, the opponent, your side and a Bo3/Bo5. The Fearless pool ledger tracks how much of each team's champion pool is left per game. Ban/pick mode writes picks onto the series board, recommends the next action, and shows how the draft moved the win probability. Export the series sheet as CSV + JSON. |
| **Scout Report** | One opponent, one page: auto-written insights with sample sizes, champion pools by role, the ban plan, what opponents ban against them, Fearless Draft behaviour per game, players and recent series. |
| **Draft Lab** | The full meta table — contest rate, ban rate, pick rate, win rate, flex roles, per-league presence. |
| **Method** | Data provenance, the Fearless compliance audit, model metrics (including the honest holdout numbers), limitations. |

![War Room](screenshots/02-draft.png)

---

## Data

* **Source:** Leaguepedia Cargo API — `ScoreboardGames` (full draft: 5 bans + 5 picks
  per side, winner, patch, date, gold/objectives) and `ScoreboardPlayers`
  (player, champion, role, KDA).
* **Scope:** 2,466 games / 1,015 series / 67 teams / 156 champions / patches
  26.01–26.20, **through 2026-11-14**.
* **Stored:** `data/raw/*.json` (as fetched), `data/draft.sqlite` (normalised),
  `data/artifacts/*.json` (what the app serves).

### Fearless Draft audit

The dataset is **fearless-compliant**: **0** same-team champion re-use events across
**868** multi-game series (1,451 games after game 1). Every pool number in the app is
therefore computed against *what a team can still pick*, not raw pick counts — which
is the whole reason this tool exists as a series planner rather than a pick-rate table.

### Cross-region calibration

A domestic Elo cannot compare a 71% LCS team with a 61% LCK team, so one offset per
home league is fitted **only on the 135 MSI/Worlds games** that link the regions
(log loss 0.53). Those offsets then adjust every team rating used by the app.

---

## Win-probability model

```
logit P(team1 wins) = b0 + w_elo · (elo_diff / 400) + w_side + Σ_c w_c · champion_presence
```

* Elo is computed chronologically (no leakage), then region-adjusted as above.
* Champion weights measure how much a champion shifts the odds **beyond team strength**
  — i.e. draft value, not team quality.
* Fit with full-batch gradient descent, L2 on champion weights (λ = 150, chosen on the
  validation window), pure numpy, no sklearn.

| Window | n | AUC (Elo + draft) | AUC (Elo only) | Log loss |
|---|---|---|---|---|
| Validation 2026-06-01 → 09-01 | 790 | **0.739** | 0.722 | 0.590 |
| Holdout 2026-09-01 → end | 228 | 0.766 | 0.773 | 0.589 |

**Honest reading:** team strength explains most of a pro game; the draft adds a small
but measurable amount in validation and is inside the noise band on the 228-game
holdout. That is why the UI shows the *team-strength prior* and the *draft effect*
separately instead of pretending the draft decides the game.

---

## Repository layout

```
server/            app.py (stdlib HTTP server) · analysis.py (scouting, recommender, model)
web/               index.html · app.js · styles.css   (vanilla, no CDN, no build)
screenshots/       war room, draft, scout report, draft lab, method
scripts/           fetch_leaguepedia.py · build_db.py · build_features.py · train_model.py · ui_check.py
data/              raw/ · draft.sqlite · artifacts/ (meta, teams, champions, model)
tests/             unit tests for the analysis layer
.idea/             PyCharm project + run configuration
.junie/            JetBrains Junie project guidelines
AI_SHOWCASE.md     how the build used AI tooling (bonus-prize write-up)
```

---

## Limitations

* No scrim data and no in-game telemetry: macro context stops at objective and gold totals.
* Champion values are patch-sensitive — a 26.10 pool is weaker evidence for a 26.20 match.
* Public scoreboard coverage is thinner in some regions, which shows up in player-level pools.
* Fearless lock is modelled per team across games 1–5 of a series (no mid-series substitutions).

## Licence

MIT — see `LICENSE`.
