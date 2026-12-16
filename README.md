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
   champion picked in the series (by either team — see *Fearless* below), tracks the
   shrinking pool, and re-prices the draft win probability as the series goes on.

It ships with **2,466 real 2026 professional games** (LCK, LPL, LEC, LCS, LCP, CBLOL,
MSI, Worlds, KeSPA Cup, Demacia Cup, Asia Masters) and runs **offline**:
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
python3 scripts/build_features.py        # → data/artifacts/*.json (pools, bans, scouting)
python3 scripts/prepare_v2.py            # → features_v2.csv, draft_v2.json, audit_v2.json
python3 scripts/train_model_v2.py        # → model.json, science.json, oos_v2.json
python3 scripts/ablations_v2.py          # → ablations_v2.json (rejected variants)
python3 scripts/make_science_figs.py     # → web/figures/*.png (300 dpi)
python3 -m pytest tests/ -q              # or: python3 -m unittest
```

---

## What is on screen

| Tab | What it does |
|---|---|
| **War Room** | Pick your team, the opponent, your side and a Bo3/Bo5. The Fearless pool ledger tracks how much of each team's champion pool is left per game. Ban/pick mode writes picks onto the series board, recommends the next action, and shows how the draft moved the win probability. Export the series sheet as CSV + JSON. |
| **Scout Report** | One opponent, one page: auto-written insights with sample sizes, champion pools by role, the ban plan, what opponents ban against them, Fearless Draft behaviour per game, players and recent series. |
| **Draft Lab** | The full meta table — contest rate, ban rate, pick rate, win rate, flex roles, per-league presence. |
| **Draft Science** | The evidence tab: dataset audit, leakage audit, rolling-origin results, calibration, per-champion draft value with 95% intervals, Fearless pool pressure, and every modelling idea that was tried and rejected. |
| **Method** | Model specification, data audit, limitations. |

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

Fearless Draft in 2026 is **global**, not per team: a champion picked in an earlier game
of a series is unavailable to **both** teams for the rest of it (LoL Esports, 2025-03-16;
retained for 2026 by Riot Competitive Operations). The dataset agrees — across **868
multi-game series (1,451 games after game 1) there are 0 re-use events, same-team *and*
cross-team**. Every pool number in the app is therefore computed against *what a team can
still pick*, and the ledger locks a champion for both sides once anyone has taken it.

Measured consequence: using each team's own top-2-per-role champions as its signature
picks, a team has lost **24.5% of that pool by game 2, 44.0% by game 3, 58.8% by game 4
and 67.6% by game 5**.

### Cross-region calibration

A domestic Elo cannot compare a 71% LCS team with a 61% LCK team, so one offset per
home league is fitted **only on the 135 MSI/Worlds games** that link the regions, and
re-fitted monthly using only games played before that month. Final offsets (centred):
LCK +77, LPL +53, LCS +27, CBLOL −3, LEC −15, LCP −138 Elo.

---

## Win-probability model

```
logit P(team1 wins) = b0 + b_elo · (elo1 − elo2)/400 + Σ_{c,role} w_{c,role} · s(c,role)
```

* Elo is computed chronologically and stored **before** the game updates it — no leakage.
  (The first build used one end-of-season table for every row; the leakage audit in
  `Draft Science` shows what that was worth: 0.699 → 0.656 AUC.)
* Champion weights are per champion **and role** (274 columns), ridge-penalised with
  λ = 200 chosen by expanding-window cross-validation inside the training data.
* `b0` is the blue-slot advantage. Leaguepedia records Team1 as the blue side — verified
  against the scoreboard markup and the gold figure in the row.

| Rolling-origin evaluation (1,390 games, 5 blocks) | Elo only | Elo + draft |
|---|---|---|
| AUC | 0.6548 | **0.6562** |
| Log loss | **0.6574** | 0.6583 |
| Brier | **0.2312** | 0.2315 |
| Accuracy | 61.8% | **63.2%** |
| ECE (10 bins) | **4.6%** | 5.4% |

**Honest reading.** Team strength explains most of a pro game. The draft adds about
+0.001 AUC (paired log-loss difference −0.0009, 95% CI −0.0054 to +0.0036) — and the
draft *edge itself* is still real out of sample: β = +0.80, 95% CI +0.17 to +1.43, worth
about −5.7 to +5.6 points at equal team strength. That is why the UI shows the
*team-strength prior* and the *draft effect* separately instead of pretending the draft
decides the game. Of 274 champion-role cells, none individually clears zero at 95%, so
the app prints intervals rather than certainties.

---

## Repository layout

```
server/            app.py (stdlib HTTP server) · analysis.py (scouting, recommender, model)
web/               index.html · app.js · styles.css · figures/   (vanilla, no CDN, no build)
screenshots/       war room, draft, scout report, draft lab, draft science
scripts/           fetch_leaguepedia.py · build_db.py · build_features.py
                   prepare_v2.py · train_model_v2.py · ablations_v2.py · make_science_figs.py
                   ui_check.py
data/              raw/ · draft.sqlite · artifacts/ (meta, teams, champions, model, science,
                   features_v2.csv, draft_v2.json, oos_v2.json, ablations_v2.json, audit_v2.json)
tests/             unit tests for the analysis layer
.idea/             PyCharm project + run configuration
.junie/            JetBrains Junie project guidelines
AI_SHOWCASE.md     how the build used AI tooling (bonus-prize write-up)
```

---

## How a judge runs it

The app is a local server, not a hosted website, so the judge-accessible build is this
repository plus one command:

```bash
git clone https://github.com/jdaun213/fearless-room-lol && cd fearless-room-lol
python3 server/app.py        # → http://127.0.0.1:8752
```

No install step, no key, no network at runtime: the database and every artefact are in the
repository. The 3-minute video walks the same flow end to end if you would rather not run it.
