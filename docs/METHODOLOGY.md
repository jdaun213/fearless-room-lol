# Methodology — how FEARLESS ROOM measures the draft

**Category 2: LoL Macro Scouting & Draft Management System**
**Build 2 (2026-12-16).** Every number below is produced by the scripts in `scripts/` from
`data/draft.sqlite`; the artefacts are committed, so a reviewer can re-run the whole chain.

---

## 1. The question, and why a coach should care

Before a series the coach needs three numbers, not three opinions:

1. **What does this opponent actually do?** — pools, ban priorities, side preference, form.
2. **How much is a draft worth?** — if we win the draft, how many points of win probability
   do we actually buy, and how sure are we?
3. **What changes in game 3, 4 and 5?** — Fearless Draft deletes champions as the series
   goes on; which picks survive to game 5?

The first is a description problem, the second is an estimation problem, the third is
bookkeeping over a shrinking set. They are answered by three different parts of the app,
and only the second one needs a statistical model. This document is mostly about the second,
because that is where most tools overclaim.

## 2. Data

| Item | Value |
|---|---|
| Source | Leaguepedia Cargo API — `ScoreboardGames` (5 bans + 5 picks per side, winner, patch, date, gold/objectives) and `ScoreboardPlayers` (player, champion, role, KDA) |
| Scope | Tier-1 2026: LCK, LPL, LEC, LCS, LCP, CBLOL, plus MSI, Worlds, KeSPA Cup, Demacia Cup, Asia Masters |
| Games / series / teams / champions | **2,466 / 1,015 / 67 / 156** |
| Period | 2026-01-14 → 2026-11-14 (305 days) |
| Draft rows | 24,660 picks (10 per game, 0 missing roles) · 23,455 bans |
| Patches | 26.01 → 26.20; **124 games carry no patch tag** in the source and are flagged, not imputed |
| Completeness | **120 games have no ban rows** and 5 more have 9 bans; picks are complete |

The pipeline is four reproducible steps:

```
scripts/fetch_leaguepedia.py   → data/raw/*.json        (rate-limit aware, resumable)
scripts/build_db.py            → data/draft.sqlite      (games / picks / bans / player_games / series)
scripts/prepare_v2.py          → features_v2.csv, draft_v2.json, audit_v2.json
scripts/train_model_v2.py      → model.json, science.json, oos_v2.json
scripts/make_science_figs.py   → figures (300 dpi)
```

## 3. Two audit findings that changed the product

### 3.1 Fearless Draft is global, not per team

Riot's own description (LoL Esports, 2025-03-16) is explicit: *"champions picked in previous
games of a best-of-series become unavailable for both teams in subsequent games."* The 2026
season keeps the format (Riot Competitive Operations).

The first build shipped the opposite assumption — that a champion was locked only for the
team that picked it — which would have overstated the pool available in games 3–5. We
tested the rule against the data: across **868 multi-game series (1,451 games after game 1)
there are 0 re-use events, same-team *and* cross-team**. So the ledger, the recommendation
engine and every pool statistic now apply the global rule.

This also produces the sharpest product number in the app: using each team's own
top-2-per-role champions as its "signature picks", a team has already lost
**24.5% by game 2, 44.0% by game 3, 58.8% by game 4 and 67.6% by game 5**.

### 3.2 The first build's rating leaked

`train_model.py` (build 1) computed one Elo table for the whole season and then scored every
game with the *final* rating. A January game was rated with a November number; the AUC it
reported (0.766) was partly memory, not prediction. `prepare_v2.py` stores the rating
**before** the game updates it, and re-fits the cross-region offsets as of each month.

Same design, same folds, same penalty, only the rating source changed:

| Rating source | AUC | Log loss | Brier |
|---|---|---|---|
| End-of-season table (build 1) | 0.699 | 0.626 | 0.218 |
| Point-in-time (build 2, shipped) | **0.656** | **0.658** | **0.232** |

Everything below uses the point-in-time number.

## 4. Ratings

Player-level Elo was tried and rejected (see §7). The shipped rating is a
chronological Elo: `K = 24`, start 1500, updated after each game.

A domestic Elo cannot compare regions that never play each other, so one offset per home
league is fitted on the **135 MSI/Worlds games** that link them:

```
logit P(team1 wins) = b·(elo1 − elo2)/400 + off[league1] − off[league2]
```

fitted by ridge-penalised logistic regression (λ = 1, offsets in Elo points). Final offsets
(centred): LCK **+77**, LPL **+53**, LCS **+27**, CBLOL −3, LEC −15, LCP −138. The offsets are
re-fitted at the start of every month using only games played before that month, so a
September rating does not use November's international results.

## 5. The model

```
logit P(team1 wins) = b0 + w_elo·(elo1 − elo2)/400 + Σ_{c,role} w_{c,role}·s(c,role)
```

* `s = +1` if team1 picked champion `c` in that role, `−1` if team2 did. **274
  champion-role columns** (a champion's value is not the same in two roles).
* `b0` is the **blue-slot advantage**, because Leaguepedia's `Team1` is the blue side —
  verified against the scoreboard markup (`side-blue` cell) and the gold figure in the row.
  Fitted: **b0 = 0.141 → +3.5 points** at equal team strength. Raw: blue won
  **1,350 of 2,466 games (54.7%, 95% CI 52.8–56.7%)**.
* Ridge penalty λ = 200, chosen by expanding-window cross-validation inside the training
  data (four validation windows, never the evaluation folds). The eight λ values tried were
  50–2,400; the curve is flat between 100 and 300, which is why the exact value does not
  matter much.

Note on 2026's **First Selection** rule: side and first pick are now separate choices. The
blue effect measured here is therefore a map-side effect, not a first-pick effect — which is
exactly the distinction Riot introduced the rule to make.

## 6. Evaluation

**Rolling origin, five blocks** (2026-05-01, 06-12, 07-24, 09-04, 10-16). Each game is scored
exactly once, by a model trained only on games that ended before its block started — so the
prediction for a May game cannot know June. 1,390 games scored.

| Block | n train | n test | λ | AUC (draft) | AUC (Elo) | Log loss (draft) | Log loss (Elo) |
|---|---|---|---|---|---|---|---|
| 05-01 → 06-12 | 1,076 | 404 | 100 | 0.6897 | 0.6872 | 0.6466 | 0.6439 |
| 06-12 → 07-24 | 1,480 | 118 | 200 | 0.6806 | 0.6552 | 0.6580 | 0.6654 |
| 07-24 → 09-04 | 1,598 | 657 | 100 | 0.6440 | 0.6429 | 0.6605 | 0.6591 |
| 09-04 → 10-16 | 2,255 | 131 | 200 | 0.6057 | 0.5976 | 0.6745 | 0.6767 |
| 10-16 → end | 2,386 | 80 | 300 | 0.6136 | 0.6092 | 0.6731 | 0.6674 |

**Pooled (1,390 games):**

| Metric | Elo only | Elo + draft |
|---|---|---|
| AUC | 0.6548 | **0.6562** |
| Log loss | **0.6574** | 0.6583 |
| Brier | **0.2312** | 0.2315 |
| Accuracy | 61.8% | **63.2%** |
| ECE (10 bins) | 4.6% | 5.4% |

Comparisons use a **paired bootstrap clustered by series** (4,000 resamples, 542 clusters),
because games inside a series are not independent:

* log loss difference (Elo − draft) = **−0.0009**, 95% CI **−0.0054 to +0.0036**, p = 0.65
* Brier difference = **−0.0003**, 95% CI **−0.0023 to +0.0016**, p = 0.73

Read plainly: **the draft block is worth about +0.001 AUC and +1.4 points of accuracy, and
nothing you could call a gain in log loss.** The model does not claim otherwise anywhere in
the product.

Calibration (Murphy decomposition): Brier 0.2315 = reliability 0.0046 − resolution 0.0185 +
uncertainty 0.2454. Reliability is the part we control and it is small; resolution is the part
that comes from actually separating teams, and it is what a rating is for.

One honesty note on accuracy: the out-of-sample window has a 56.8% team-1 base rate, so
"always say team 1" scores 56.8%. The model's 63.2% is +6.4 points over that, and AUC/log
loss are the more meaningful summaries.

## 7. What was tried and rejected

All under the same five blocks (`data/artifacts/ablations_v2.json`). The ablation uses a
single fixed penalty per row; the shipped evaluation lets each block choose its own λ inside
the training window, which is why the headline number (0.6562) differs slightly from the
λ = 200 row below (0.6567):

| Variant | AUC | Log loss |
|---|---|---|
| Elo only | 0.6548 | 0.6574 |
| Elo + draft (λ=100 / 200 / 300 / 1000) | 0.6562 / **0.6567** / 0.6565 / 0.6556 | 0.6583 / 0.6572 / 0.6570 / 0.6570 |
| Margin-of-victory Elo (K=32) + draft | 0.6552 | 0.6568 |
| Player-level Elo + draft | 0.6471 | 0.6588 |
| Blended team/player rating + draft | 0.6555 | 0.6559 |
| Elo + draft + form/rest/patch exposure | 0.6565 | 0.6569 |
| Elo + draft + 67 team fixed effects (λ=10 / 100) | 0.6427 / 0.6555 | 0.6750 / 0.6586 |

Nothing beats the simple form by more than noise, and several "obviously better" ideas
(player ratings, team fixed effects) are worse because they add parameters faster than they
add information. A recency-weighted two-stage champion estimator was also tried and scored
0.63–0.64 AUC, so it was dropped.

## 8. Draft value: how big, and how sure

The fitted draft edge (sum of champion-role weights on your side minus theirs) has a
distribution of −0.229 (5th pct) to +0.223 (95th pct) logit — i.e. **about −5.7 to +5.6
points of win probability at equal team strength**, SD 3.4 points.

Out of sample, the edge predicts the result: **β = +0.80 (SE 0.32, 95% CI +0.17 to +1.43)**.
The interval excludes zero, so the draft carries real signal; it is simply smaller than the
team-strength signal — the same order as the side advantage.

At the individual level, however, the data is thin: of 274 champion-role cells, **none
clears zero at 95%** (1 at 90%, 2 at 80%) once you account for how many cells you are
testing. The app therefore prints intervals, not star ratings, and the Draft Science tab says
so in one line. The honest statement is: *the draft matters in aggregate, not through one
magic pick.*

## 9. Limitations

* No scrim data; public stage games only. A team's scrim draft can differ from its stage draft.
* No in-game telemetry (GRID was optional). Objective and gold totals per game are the only
  macro context.
* Champion values are patch-sensitive: a 26.10 value is weak evidence for a 26.20 match. The
  model does not pool across patches explicitly; the ridge penalty does it implicitly.
* 124 games carry no patch tag and 120 no ban rows in the source; they are used but flagged.
* 2026 is a single season. The 2027 season will need the same audit, not a copy of these numbers.
* The blue-side effect is measured on this dataset; side win rates move with patch (Riot's own
  First Selection note says as much), so the +3.5 points is a season average, not a constant.

## 10. Reproducing

```bash
python3 scripts/fetch_leaguepedia.py     # only if data/raw/ is missing (needs network)
python3 scripts/build_db.py              # → data/draft.sqlite
python3 scripts/prepare_v2.py            # → features, draft matrix, audit
python3 scripts/train_model_v2.py        # → model.json, science.json, oos_v2.json
python3 scripts/ablations_v2.py          # → ablations_v2.json
python3 scripts/make_science_figs.py     # → figures
python3 -m pytest tests/ -q              # 10 tests
python3 server/app.py                    # → http://127.0.0.1:8752
```

## References

1. Leaguepedia Cargo API — `ScoreboardGames`, `ScoreboardPlayers`, `ScoreboardGames` table
   schema (lol.fandom.com/wiki/Special:CargoTables/ScoreboardGames).
2. LoL Esports, *Fearless Draft Takes Over 2025* (2025-03-16) — the "unavailable for both
   teams" wording.
3. Riot Games Competitive Operations, *League of Legends 2026* — Fearless Draft retained;
   *Season Start 2026* (2026-01-08) — First Selection (side vs first pick).
4. Elo, A. (1978). *The Rating of Chessplayers, Past and Present.*
5. Murphy, A. H. (1973). A new vector partition of the probability score. *J. Appl. Meteorology.*
6. Efron, B. & Tibshirani, R. (1993). *An Introduction to the Bootstrap* — clustered resampling.

---

*Design rule for this repository: if a number appears in the UI, it is in an artefact; if it
is in an artefact, a script produced it; if a script produced it, the command is in §10.*
