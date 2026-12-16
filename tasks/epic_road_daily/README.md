# EpicRoadDaily — Epic Road daily missions

English-client daily event module. It opens **Event → Special Event → Epic
Road → Mission Details → Daily Missions**, reads the four daily rows with
English OCR, claims only rows whose counter is complete and whose control is a
Claim-like button, then closes the dialog and returns to the lobby.

The four expected task identities are Arena 3, Arena 5, Energy 100 and Energy
200. Progress is produced by Arena/Combat or manual play; this module never
presses **Go**, never opens **Season Missions**, and never touches a shop.

## Safety

- Language gate: runs only when the resolved asset language is `global_en`.
- A row is `pending` only when `current >= total` **and** the OCR text starts
  with Claim/Receive/Reward. `Go` is accepted only while `current < total`.
- After every click the task waits for the reward popup and requires the same
  task identity to show its claimed check mark. It retries an unconfirmed click
  at most three times, then fails without advancing to another row.
- Any missing, duplicate, unreadable or inconsistent row fails the whole read.
- If anything remains incomplete after a successful read, the task wakes again
  in 60 minutes so later Arena/Combat progress can finish the missions. When all
  four rows are claimed it sleeps until the next server update.

## Configuration

The task has its own switch in **Daily → Epic Road: daily missions**:

- `Scheduler.Enable` (default `false` in new profiles)
- `EpicRoadDaily.ClaimDailyRewards` (default `true`)

The scheduler entry is independent from `JourneyCheckIn` and from the existing
Chinese-oriented `LimitedActivity` task.

## Verification and captured UI

Live English captures are stored in
`tests/fixtures/global_en/epic_road_home.png` and `epic_road_daily.png`.
On the live account all four rows were at zero (`Go`). Automated live runs
verified Event-hub navigation, OCR of all four English rows, the safe
no-claim/close path and the one-hour next-run delay. Claim/receipt/reordering
replays are covered in `tests/global_en/test_event_daily.py` using explicit
synthetic states because no completed daily row existed on the account.

Run the focused tests:

```sh
.venv/Scripts/python.exe -B -m dev_tools.testing.run_offline_tests --suite event_daily
```
