# JourneyCheckIn — Record of the Journey

English-client daily event module. It opens **Event → Special Event → Record of
the Journey**, finds the gold-highlighted day cell and claims it once. The
separate green **Catch-Up Check-In** button is never pressed: that dialog sells
missed days for skystones.

## Safety

- Language gate: runs only when the resolved asset language is `global_en`.
- One click per run. The highlight must disappear for three consecutive frames
  (after dismissing the English reward popup) before the claim is confirmed.
- If no day is highlighted, the task treats the daily reward as already
  claimed/unavailable and schedules the next server update.
- A failed confirmation schedules a retry in 30 minutes instead of clicking
  blindly again.

## Configuration

The task has its own switch in **Daily → Record of the Journey**:

- `Scheduler.Enable` (default `false` in new profiles)
- `JourneyCheckIn.ClaimDailyReward` (default `true`)

Both the Russian and English WebUI names are supplied. Enabling or disabling
this task has no effect on `EpicRoadDaily` or any other task.

## Verification and captured UI

Live English captures (1280×720, `global_en`) are stored in
`tests/fixtures/global_en/journey_ready.png`, `journey_claimed.png` and
`journey_reward_popup.png`. On the live client the highlighted day was claimed
manually and the resulting `+25` reward popup was observed. Automated live runs
verified Event-hub navigation from the lobby, switching to this event from the
Epic Road tab, and the already-claimed path (no click, next run shifted to the
next server update). The highlight-click/confirmation path is covered by the
offline frame replay in `tests/global_en/test_event_daily.py`.

Run the focused tests:

```sh
.venv/Scripts/python.exe -B -m dev_tools.testing.run_offline_tests --suite event_daily
```
