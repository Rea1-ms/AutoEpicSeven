# Arena: weekly rewards and real opponents

## Weekly ranking reward

`Arena.ClaimWeeklyRewards` controls whether the `Weekly Rank Reward Selection`
popup shown during Arena entry may be handled. `Arena.WeeklyReward` selects the
configured card (`Skystone` or `MysticMedals`); the bot clicks that card, waits
for its own selected border and only then presses `Receive`. With
`ClaimWeeklyRewards=false` the popup is left untouched and Arena stops without
claiming; DataUpdate skips the Arena snapshot while that setting is off.

English popup templates live in `assets/global_en/arena/weekly_rewards/`.

## Real opponents

`Arena.OpponentType=NPC` keeps the original NPC Challenge behaviour.
`Arena.OpponentType=Real` switches to the `Opponents` tab. Before each round the
bot reads all three visible opponents (English UI) with `tasks/arena/real_opponents.py`:

1. the visible hero level badges (1–60) for each row;
2. the player name and points where OCR is confident;
3. `estimated win chance = round(100 × (1 − sum(hero levels) / 240))`;
4. the weakest readable opponent is selected only if its estimate is at least
   `Arena.RealOpponentMinWinChance` (default 70%).

If any of the three rows cannot be read or no row reaches the threshold, the
round returns `no_safe_opponent` and no row or Challenge button is clicked. The
estimate is a heuristic based on visible defense levels, not a guarantee: gear,
artifacts and the attacker's actual team are not visible on the Opponents list.
Fast battle is forced off for real-opponent rounds; the normal auto-fight path
is used. Real-opponent templates are currently English only; other UI languages
fall back to NPC mode with a warning.

## Statistics and calibration data

Every completed real-opponent round appends one JSON object to
`config/arena_stats/<config-name>.jsonl` (ignored by git). The record contains:

- seen opponent data: name, row index, points, all visible hero levels, hero
  count, sum/max level and number of level-60 heroes;
- our side: selected team CP read from `Team CP` on the preparation screen;
- the heuristic estimate and the configured minimum chance;
- Arena rating before `Challenge` and after returning to the list, rating
  delta and the inferred outcome (`win`, `loss` or `unknown`);
- timestamp and a schema version.

The outcome is inferred only from the Arena rating change
(`rating_after > rating_before` = win, `<` = loss). If either OCR read fails or
the rating does not change, the row is kept as `unknown` and is excluded from
win-rate/Brier calculations. This data can later be grouped by predicted
chance or by enemy level sum to tune `estimate_win_chance()` without guessing.

Show the accumulated report from the project root:

```powershell
.venv\Scripts\python.exe -m tasks.arena.stats --config en_dev
.venv\Scripts\python.exe -m tasks.arena.stats --config en_dev --json
```

The report shows wins/losses/unknown, mean predicted vs observed win rate,
Brier score (lower is better) and separate tables for chance buckets and
enemy level-sum buckets. Statistics start with the next completed Real round;
history from before this feature was added is not reconstructed.
