# ArteraIdleForge — event Strike automation

English-client event module for **Artera's Idle Forge**. It opens the event
from the lobby and presses the free **Strike** button a configurable number of
times. Strike advances crafting progress and completes forge items; after
enough progress the game may open a **Forge Level Up** overlay, which this
task closes automatically before continuing.

## Scope and safety

- Language gate: runs only for `global_en`.
- Only the free Strike button is pressed. The task does not sell equipment,
  buy upgrades, spend event currency, use Request/Exchange (locked on this
  account) or claim Challenge/Mission rewards.
- Repeated clicks on the same button are intentional; only that button's
  click-record entry is cleared before each Strike so the generic anti-loop
  guard does not fire after ten presses.
- The default is 30 strikes per run, bounded to 0–200. Strike is free: manual
  testing changed crafting progress without changing the account's event
  currencies.
- Timeout or leaving the event page stops the run with a 30-minute retry; a
  successful run returns to the lobby and sleeps until the next server update.

## Configuration

Available under **Daily → Artera's Idle Forge: strikes**:

- `Scheduler.Enable` (default `false` in new profiles)
- `ArteraIdleForge.StrikeCount` (default `30`, allowed `0–200`)

## Captured UI and verification

Fixtures: `tests/fixtures/global_en/artera_idle_forge.png`,
`artera_idle_forge_spent.png`, `artera_idle_forge_crafted.png` and
`artera_idle_forge_level_up.png`. Live run pressed 30 Strikes, automatically
closed the observed **Forge Level Up** overlay, returned to the lobby and
delayed the next run to the next server day. An earlier live attempt exposed
the generic ten-click guard; it was fixed by clearing only the Strike
button's click record, after which the full 30-strike run passed.
