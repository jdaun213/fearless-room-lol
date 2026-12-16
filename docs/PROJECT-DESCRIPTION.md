# Project description — paste into Devpost "About the project"

**FEARLESS ROOM — a draft war room that remembers every ban.**

## The problem

A pro League of Legends coach walks into a best-of-five with three things to know: what the
opponent actually picks when it matters, which of those picks to deny first, and what is left
of both champion pools by game four. Today that lives in spreadsheets, screenshots and memory —
and it breaks exactly when Fearless Draft shrinks the pool.

## What it does

FEARLESS ROOM is a local coaching platform built around one opponent and one series.

* **Scout Report** — pick an opponent and get champion pools by role, ban priorities, the
  champions rivals already ban against them, side preference, recent form, head-to-head, and a
  game-by-game Fearless profile. Every line carries its sample size.
* **War Room** — a Bo3/Bo5 board that enforces Fearless Draft the way the 2026 season actually
  played it: **a champion picked in an earlier game is locked for both teams**. The audit backs
  that up — 0 re-use events across 868 multi-game series, same-team *and* cross-team. A pool
  ledger shows how many champions each role has left before the next game, so "which role runs
  out first" is a number, not a hunch.
* **Recommendations with receipts** — ban and pick suggestions are scored from comfort density,
  win-rate lift over that team's own baseline, role flex, how often rivals already ban the
  champion against them, and how thin their pool is in that role. Each suggestion prints the
  evidence, so a coach can reject it.
* **Live draft impact** — a win-probability gauge that separates the team-strength prior from
  what the draft has added so far, plus the champions that moved the number.
* **Draft Science** *(new in this build)* — the evidence tab: dataset audit, the leakage audit,
  rolling-origin results, calibration curve, per-champion draft value with confidence intervals,
  Fearless pool pressure, and the list of modelling ideas that were tried and rejected.
* **Series sheet export** — the whole plan as CSV + JSON. No spreadsheets involved.

## Data

2,466 real professional games, 1,015 series, 67 teams, 156 champions, patches 26.01–26.20,
through 2026-11-14 — LCK, LPL, LEC, LCS, LCP, CBLOL, MSI, Worlds, KeSPA Cup, Demacia Cup and
Asia Masters, from the Leaguepedia Cargo API (full draft: five bans and five picks per side,
winner, patch, gold and objectives). 24,660 picks and 23,455 bans.

Three things we verified instead of assuming:

* **Fearless is global.** Riot's wording is "unavailable for both teams"; the data agrees —
  **0 same-team and 0 cross-team re-use events across 868 multi-game series** (1,451 games after
  game 1). The first build had assumed per-team locks; this build corrected the ledger, the
  recommender and every pool statistic.
* **No leakage.** The first build rated every game with the end-of-season Elo table. This build
  stores the rating before the game updates it and re-fits the cross-region offsets monthly.
  Same protocol, honest numbers: AUC **0.699 → 0.656**.
* **Cross-region calibration.** One offset per home league, fitted only on the 135 MSI/Worlds
  games that link the regions (LCK +77, LPL +53, LCS +27, CBLOL −3, LEC −15, LCP −138 Elo).

The app runs **offline**: Python 3 standard library, vanilla JavaScript and SQLite, with the raw
data, the built database and every artefact committed. No API key, no account, no cloud service.

## What the model actually claims

Rolling-origin evaluation: five time blocks, 1,390 games, each scored once by a model trained
only on earlier games; intervals from a bootstrap clustered by series.

| Metric (1,390 out-of-sample games) | Elo only | Elo + draft |
|---|---|---|
| AUC | 0.655 | **0.656** |
| Log loss | **0.657** | 0.658 |
| Brier | **0.231** | 0.232 |
| Accuracy | 61.8% | **63.2%** |
| Calibration error (ECE) | **4.6%** | 5.4% |

* **Team strength is the game.** 274 champion-role terms buy about +0.001 AUC and +1.4 points
  of accuracy — real, but small (paired log-loss difference −0.0009, 95% CI −0.0054 to +0.0036).
* **The draft is real, and modest.** Out of sample the draft edge has a positive slope
  (β = +0.80, 95% CI +0.17 to +1.43). At equal team strength the 5th–95th percentile draft is
  worth about −5.7 to +5.6 points of win probability. Enough to decide a close series; not
  enough to overturn a bad matchup.
* **Blue side is worth about as much as a good draft.** Blue won 54.7% of 2,466 games
  (95% CI 52.8–56.7%); the fitted edge is +3.5 points at equal strength.
* **Fearless pressure is measurable.** Using each team's own top-2-per-role picks as its
  signature pool, a team has lost 24.5% of it by game 2, 44.0% by game 3, 58.8% by game 4 and
  **67.6% by game 5**.
* **No single champion is proven.** Of 274 champion-role cells, none clears zero at 95% once
  multiple testing is considered, so the app prints intervals instead of a leaderboard of
  certainties.

That last set of sentences is the product: a tool that tells a coach what it knows, how sure
it is, and where it stops knowing.

## JetBrains tools and what each one did

* **PyCharm** — the project home. `.idea/` (module, SDK, VCS mapping) and the **FEARLESS ROOM**
  run configuration are committed, so the repo opens as a working PyCharm project and *Run*
  starts the server on `127.0.0.1:8752`; the unit tests in `tests/` run from the same project.
* **Junie** — `.junie/guidelines.md` captures the rules the coding agent worked under (standard
  library only in `server/`, global Fearless lock, every recommendation must expose evidence,
  never change a number without changing the pipeline, never score a game with a future
  rating). Pointing Junie at the repo keeps those rules in force.
* **JetBrains Air / AI coding agents** — used to iterate on the analysis layer and the UI with an
  agent reviewing changes against the same guidelines.

## Why it matters

Cloud9's coaches are the users: a category-2 entry that answers "what do they ban first", "what
is left in game 5" and "what does banning X actually buy us" with countable evidence — and that
refuses to invent certainty it does not have. The same build works for any team in the dataset;
swap the dropdown and the report regenerates.

## What's next

GRID telemetry for jungle pathing and objective setup, scrim ingestion behind the same schema,
patch-aware pool weighting, a live pick/ban clock for stage use, and the same audit re-run on the
2027 season as soon as the first split lands.

**Repository:** https://github.com/jdaun213/fearless-room-lol · **Demo video:** `<YouTube URL>` · **Bonus write-up:** `AI_SHOWCASE.md` in the repo
