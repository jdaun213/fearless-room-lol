# AI_SHOWCASE — how FEARLESS ROOM was built with AI tooling

*Bonus-prize write-up: “Best AI-Powered Workflow Story”.*

## The constraint that shaped the build

A pro-coaching tool only earns trust if a coach can trace every number back to a game.
So the build was organised around one rule: **the AI writes code, the data writes the
numbers.** Anything the UI shows must come out of `data/artifacts/*.json`, which comes
out of the SQLite build, which comes out of the raw Leaguepedia rows. When a number in
the app looked wrong, the fix was always in the pipeline — never in the template.

## Where the agent did the heavy lifting

| Step | What AI did | What a human decided |
|---|---|---|
| Data acquisition | Wrote the Cargo API pager with retry/backoff, resumable JSON cache, and the normaliser that turns “5 bans + 5 picks” strings into relational rows. | Which pages count as tier-1 2026, and that academy pages must stay out. |
| Feature engineering | Wrote the empirical-Bayes shrinkage, per-role pool aggregation, ban profiles, Fearless pool audit, and the cross-region Elo calibration fit on MSI/Worlds games. | The half-life for recency weighting and what “comfort” means for a coach. |
| Modelling | Implemented the logistic draft model in numpy (gradient descent + L2), the chronological split, AUC/log-loss/Brier, and the calibration table. | The decision to ship an honest holdout instead of a flattering in-sample score. |
| Front end | Built the war-room board, pool ledger, scout report and meta table in vanilla JS with no build step. | The interaction model: ban/pick mode first, recommendations second. |
| Verification | Wrote 10 unit tests plus a headless-UI smoke script that drives the real page and captures screenshots. | Which flows must work before the video was recorded. |

## Two moments where AI output was rejected

1. **A flattering model.** The first draft reported a 0.708 training AUC and hid the
   holdout. On a chronological split the draft model actually *lost* to an Elo-only
   baseline. The fix was not a better story — it was a better feature (region-adjusted
   Elo fitted only on international games), after which validation AUC went 0.722 → 0.739
   and the holdout became reportable. The app still shows the draft effect as a small
   delta rather than a headline.
2. **A pretty lie in the UI.** An early build showed only three “comfort” champions and
   no sample sizes. Judges and coaches cannot audit that, so every recommendation now
   prints `n`, share, win-rate lift and sample counts, and the report shows the games
   where a pool is thin instead of a single headline pick.

## Reproducing the workflow in JetBrains

* Open the repository in **PyCharm** — `.idea/` (module, SDK, VCS mapping) and the
  **FEARLESS ROOM** run configuration are committed, so *Run* starts the app on
  `127.0.0.1:8752`.
* `.junie/guidelines.md` holds the project rules the agent worked under (stdlib only in
  `server/`, fearless is per team, every recommendation must expose evidence).
  Point **Junie** at it and ask for a change — the rules travel with the repo.
* DataGrip (or the PyCharm database panel) opens `data/draft.sqlite` directly: the
  `picks`, `bans` and `games` tables are the ground truth behind every chart.

## What AI did *not* do

It did not invent matches, opponents or pool sizes. The 2,466 games, 1,015 series and
868 multi-game Fearless series are countable in `data/draft.sqlite`, and the audit that
proves zero champion re-use is a query, not a claim.

---

## Second pass: when the agent had to argue against its own build

The first submission-ready build reported a holdout AUC of 0.766. Before shipping, the
agent was asked to re-derive every number from scratch. It found two things the first pass
had gotten wrong, and both were *product* bugs, not typos:

1. **The Elo feature leaked.** `train_model.py` computed one end-of-season rating table and
   used it for every row, so a January game was "predicted" with a November rating. The
   honest number, same folds and same design, is 0.656 (AUC) — the audit is in the app's
   *Draft Science* tab, side by side with the old one.
2. **Fearless was implemented backwards.** The build treated the lock as per team; Riot's
   wording and the data (0 cross-team re-use across 868 series) both say it is global. That
   changed the war-room ledger, the recommendation engine and every pool statistic.

What the agent did with the rest of the pass is the part worth copying: it wrote a
point-in-time feature pipeline, rebuilt the model per champion *and* role, put the
evaluation on five rolling-origin blocks with a series-clustered bootstrap, and then wrote
`ablations_v2.py` — a ledger of eight alternative models (margin-of-victory Elo, player-level
Elo, blended ratings, team fixed effects, form/rest/patch features…) that were tried and
rejected. The shipped model is the simplest one that survives the protocol. The conclusion
it had to report — *the draft adds about +0.001 AUC over team strength* — is less exciting
than the number it replaced, and it is the one in the UI.

Rules the agent worked under, now written into `.junie/guidelines.md` so the next pass
inherits them: never score a game with a future rating; print intervals where the sample is
thin; if a metric gets worse, report it; and when the data contradicts the product story,
change the product.
