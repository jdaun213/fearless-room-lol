# FEARLESS ROOM — project guidelines (JetBrains Junie)

## What this project is
A local draft war room for a pro League of Legends coaching staff. Python standard
library server + vanilla JS front end, reading pre-built JSON artifacts. No build step,
no npm, no cloud services.

## Ground rules for an agent working here
1. **Stdlib only in `server/` and `scripts/`** except `scripts/train_model.py`, which may
   import numpy. If you need a new dependency, stop and ask.
2. **Never change a number in the UI without changing the pipeline that produced it.**
   All metrics come from `data/artifacts/*.json` produced by
   `scripts/build_features.py` and `scripts/train_model.py`.
3. **Fearless Draft is per team, not per game.** A champion picked by team A in game 1 is
   locked for team A for the rest of the series; it is still available to team B.
   Any change to draft state must preserve that rule.
4. **Every recommendation must expose its evidence** (n, share, win-rate lift, flex,
   ban respect). Never add a recommendation that a coach cannot audit.
5. **Keep the honesty rules.** If a model metric gets worse, report it. Do not
   cherry-pick a window.
6. Use `data/draft.sqlite` for new queries; add the derived value to
   `build_features.py` rather than computing it in the browser.

## Layout
- `server/app.py` — HTTP routing and static files
- `server/analysis.py` — scouting reports, ban/pick scoring, win probability
- `scripts/` — fetch → build_db → build_features → train_model
- `web/` — index.html, app.js, styles.css
- `tests/` — unit tests for the analysis layer

## Run / test
- Run: `python3 server/app.py` (PyCharm run configuration “FEARLESS ROOM”)
- Test: `python3 -m unittest discover -s tests`
