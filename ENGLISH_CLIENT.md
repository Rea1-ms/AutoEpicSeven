# English client (`global_en`) support

Set **Emulator → GameLanguage** to `en` and PackageName to `OVERSEA-Play`. The bot then uses the
templates in `assets/global_en` and falls back to `share`, then `global_cn`, then `cn` for anything
that has no English template (icons without text work as-is; Chinese text never matches).

## Verified on a live English client

| Task | Status | Notes |
| --- | --- | --- |
| Restart / login | works | `Tap to Start` title, patch/login flow |
| SanctuaryDaily | works | claim rewards, countdown OCR, scheduling |
| SanctuaryMonthly | works | 40 purifications, level/tier/balance OCR |
| Mail | works | sorting, receive, `6d left` parsing; link-mails not seen yet |
| PetsGift | works | uses shared icons |
| Gacha | works for the daily free draw, partial | English Free button, Back button, selected/unselected Covenant tab (two scroll positions) and used-state templates added. Live: the manual free draw produced a 3★ Ezra and returned to the paid summon page; the automated task selected the Covenant tab, recognised "already used" and scheduled the next server update without drawing again. The successful automated free click was not repeated because the one daily draw had already been spent during discovery |
| Store | works | entry, daily free item, 40 energy and arena flags purchases, buy confirm |
| Story (Episode, main mode) | works | skips scenes (Skip then Confirm), picks supporter and team, auto battle, result and Story Clear popups; four stages in a row verified. Boss fights without auto combat stop for manual play by design |
| Reputation (new task) | works | claims the achievement rewards tab by tab with Receive All; icon based, so it works in every client language |
| JourneyCheckIn (new task) | works, live partial | claims the highlighted free daily cell in Record of the Journey; live runs verified Event-hub navigation, tab switching and the already-claimed path. The highlighted day was claimed manually during discovery; the automated click/confirmation path is replayed offline from the live capture |
| EpicRoadDaily (new task) | works, live partial | opens Epic Road → Mission Details → Daily Missions, OCRs all four English rows and closes safely. All four live rows were at zero, so the claim/receipt path is replayed offline with synthetic states |
| GoldenDestiny (new task) | works, live used-state path | opens the lobby event, reads the summon button by OCR and presses only `Free`. The free summon was consumed manually during discovery (`0/25 → 1/25`); the live task verified paid-state detection, Back navigation and next-day scheduling. Never presses numeric-priced summons |
| ShadowCompany (new task) | works, live scan; claim observed manually | opens Battle → Seasonal → Shadow Company → Request Rewards, checks seven visible rank columns and dismisses `Receive Reward`. Rank 1 (3 green crystals + 50 Shadow Coins) was claimed manually; the live task verified navigation, safe locked/claimed columns and return to lobby. Does not play Strategic Archive |
| ArteraIdleForge (new task) | works, live verified | opens the lobby forge, presses free Strike (default 30, 0–200), closes `Forge Level Up` automatically and returns to the lobby. Does not sell inventory, buy upgrades or claim Challenge conditions |
| Dimensional Exploration (Journey of the Stars) | works for a full run | entry, lobby, starting supply, hero recruitment, map, battles, events (via event sampling), rest, supply, loot, settlement; one complete run verified. Unknown English events are played by the cheapest-option sampler, not the Chinese event table. Shop, boss, revive and sacrifice screens were not met yet |
| Pets | works with auto-release | free adoption, result banner, already-used path; Release → Auto Select (Lv.1 only, configured grades, Special Pets excluded by default) can free a full pack before adoption. Settings: `Pets.AutoReleaseLowGrade`, `Pets.ReleaseGradeS/A/B/C/D`, `Pets.IncludeSpecialPets`. Manual release of 8 C/D pets verified (30/30 → 22/30, +8,000 Gold, +8 Crystals of Memories) |
| Arena | works with fixes | NPC challenge/battle/result; weekly reward popup: English `Receive`, both selected borders and Skystone/MysticMedals choice work; `OpponentType=Real` reads the three real players, estimates win chance from visible hero levels, selects the weakest safe opponent and completes a real battle with auto-fight; completed Real fights append JSONL stats with rating/team-CP/outcome |
| Knights | works, guild verified | Guild Home/Activities, Weekly Reward Chest, Aid donation + request aid, Weekly Mission and Guild War status (`3/3`) live verified. Guild War `You will be redirected…` popup now closes; expanded padded search fixes skipped later Aid rows (donates 1 Spirit Bloom + 2×2 Newbie Penguins). Team battle only reads attack count/reminder. World Boss remains disabled (needs `CHOOSE_TEAM` etc. English templates and supporter assignment); Member Shop skipped while all purchase limits are 0 and its English item/action templates are still absent |
| SecretShop | works | entry, scan, buy confirm, auto-refresh countdown; a real bookmark purchase not seen yet |
| DataUpdate | works | numeric OCR only |
| MissionReward | partial | rewards are claimed; the daily mission list is read only for Chinese clients |

Not adapted: Combat on the global server (disabled in code), penguin purchases (Chinese only).

Two new English-only daily tasks are registered with independent scheduler and
action toggles, both off by default: **Record of the Journey**
(`JourneyCheckIn`) and **Epic Road: daily missions** (`EpicRoadDaily`). See
`MODULE_AUDIT_RU.md` for the full module audit and
`tasks/journey_checkin/README.md`, `tasks/epic_road_daily/README.md` for details.

Rift is still locked on the test account. Automaton Tower and Hall of Trials are
visible under Battle → Seasonal → Shadow Information Broker's Request, but their
existing code and templates remain Chinese-only. The Event hub itself is open;
English support now covers Record of the Journey and Epic Road only. The dated
event modules (Alencia, Huche shop, Meirin, E7WC, Chun, ...) still belong to
past Chinese-client events and remain unavailable to English profiles.

## Adding a template

1. Put the English client in the state that shows the button and take a screenshot.
2. `python -m dev_tools.assets.make_en_asset SHOT assets/global_en/<same path as global_cn>/NAME.png L T R B --auto`
   crops the area (`--auto` shrinks it to the bright text).
3. `sh dev_tools/assets/regen_en.sh` regenerates the wrappers and keeps only real `global_en` changes.
4. `python -m dev_tools.assets.list_missing_en [module]` lists wrappers that still lack an English template.
5. Add a fixture and a case to `tests/global_en/` and register it in `tests/inventory.json`.

The game hides its whole UI after about a minute without input. The bot now notices the bare lobby
(`LOBBY_BACKGROUND`) while no page is recognised and taps once to bring the interface back.

Several other features stay gated to the overseas Chinese client in code (`server.lang == 'global_cn'`):
activities, Automaton Tower, dungeon helpers, guild shop purchases and the daily mission list.

## Dimensional Exploration on the English client

Start it from Tools. Turn on **Event sampling** (the Chinese event table does not match English text; the
sampler plays unknown events by trying the cheapest option and records what happened). Hero priorities are
entered as English names (`Armin > Adventurer Ras`); while the Chinese defaults are in place the English defaults
`Knight: Armin > Adventurer Ras`, `Warrior: Khawazu > Taranor Guard > Mercenary Helga` are used.

Shop, boss, revive and reward screens were exercised on a live English client. The shop page is recognised from
its first offer card, two-line English item names are joined before the policy reads them, theme-locked slots are
skipped, and a purchase runs through the Purchase dialog with its fragment-balance receipt (Future Investment
bought for 50 fragments). Boss Battles preview and floor clear work; the boss victory scene is skipped with the
shared story controls, and the area advances (Outer Area to Central Area). Hero Revival reads dead rows labelled
"Revival Required", selects a hero and confirms it. The event reward card's Continue Exploration and the
unclaimed-rewards confirmation are handled as well; a sampled loot-cost event selected the ordinary loot card,
confirmed the English Select (1/1) counter and paid it. The giant-eye event introduction (both the opening and
the follow-up paragraph) advances on a tap, and the dark All-Class Recruitment Ticket picker is recognised and
used. Three complete runs settled for +54, +84 and +17 starlight (155 total, 3/3); the third ended through the
failed-run screen, which the existing failed check closed. Re-entering the title afterwards shows Theme Level
Lv.6 (up from Lv.1) and the lobby's Level 1 button opens the difficulty list, where only Easy 01 is selected by
default; the bot leaves the difficulty unchanged. Daily and new-player check-in overlays over the lobby are now
closed through English Confirm templates, and the hidden-lobby recogniser also matches a lobby whose background
characters differ. Still unverified: selecting a higher difficulty, and any reward granted by a theme level-up
popup (none appeared).
