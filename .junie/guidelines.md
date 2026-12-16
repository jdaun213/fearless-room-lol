# FEARLESS ROOM — project guidelines (JetBrains Junie)

## What this project is
A local draft war room for a pro League of Legends coaching staff. Python standard
library server + vanilla JS front end, reading pre-built JSON artifacts. No build step,
no npm, no cloud services.

## Ground rules for an agent working here
1. **Stdlib only in `server/`.** `scripts/` may import numpy (model fitting) and
   matplotlib (figures); the server itself never does. If you need anything else, stop and ask.
2. **Never change a number in the UI without changing the pipeline that produced it.**
   Every metric comes from `data/artifacts/*.json`, produced by `scripts/prepare_v2.py`
   and `scripts/train_model_v2.py`. No hand-typed numbers, anywhere.
3. **Fearless Draft is GLOBAL in 2026.** A champion picked in an earlier game of a series
   is locked for **both** teams for the rest of it (LoL Esports 2025-03-16; retained for
   2026 by Riot Competitive Operations). The data audit confirms it: 0 same-team and 0
   cross-team re-use events across 868 multi-game series. Any change to draft state must
   preserve that rule — the old per-team assumption was wrong and overstated late-series pools.
4. **No leakage.** A game may only be scored with information that existed before it: the
   pre-game Elo, and champion weights fitted on earlier games. Never score a historical game
   with a rating or a weight fitted on later games. If you add a feature, add it to the
   point-in-time pipeline, not to the template.
5. **Every recommendation must expose its evidence** (n, share, win-rate lift, flex,
   ban respect). Never add a recommendation that a coach cannot audit.
6. **Keep the honesty rules.** If a metric gets worse, report it. Print intervals where the
   sample is thin. The model currently buys about +0.001 AUC over Elo alone — say that,
   do not round it up to a story.
7. Use `data/draft.sqlite` for new queries; add derived values to
   `scripts/build_features.py` or `scripts/prepare_v2.py` rather than computing them in the browser.

## Layout
- `server/app.py` — HTTP routing, static files, `/api/science`
- `server/analysis.py` — scouting reports, ban/pick scoring, win probability
- `scripts/` — fetch → build_db → build_features → prepare_v2 → train_model_v2 → figures
- `web/` — index.html, app.js, styles.css, figures/
- `tests/` — unit tests for the analysis layer

## Run / test
- Run: `python3 server/app.py` (PyCharm run configuration “FEARLESS ROOM”)
- Test: `python3 -m pytest tests/ -q`
- Rebuild: `python3 scripts/prepare_v2.py && python3 scripts/train_model_v2.py`
