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
| Gacha | partial | Covenant tab and the already-used path work; the free-summon buttons were not on screen (free summon spent) |
| Store | works | entry, daily free item, 40 energy and arena flags purchases, buy confirm |
| Story (Episode, main mode) | works | skips scenes (Skip then Confirm), picks supporter and team, auto battle, result and Story Clear popups; four stages in a row verified. Boss fights without auto combat stop for manual play by design |
| Reputation (new task) | works | claims the achievement rewards tab by tab with Receive All; icon based, so it works in every client language |
| Dimensional Exploration (Journey of the Stars) | works for a full run | entry, lobby, starting supply, hero recruitment, map, battles, events (via event sampling), rest, supply, loot, settlement; one complete run verified. Unknown English events are played by the cheapest-option sampler, not the Chinese event table. Shop, boss, revive and sacrifice screens were not met yet |
| Pets | works | free adoption, result banner, already-used path |
| Arena (NPC) | works | challenge, battle, result confirm; weekly reward claim not seen yet |
| Knights | works | donation, request aid, weekly mission; team battle/world boss/shop untested |
| SecretShop | works | entry, scan, buy confirm, auto-refresh countdown; a real bookmark purchase not seen yet |
| DataUpdate | works | numeric OCR only |
| MissionReward | partial | rewards are claimed; the daily mission list is read only for Chinese clients |

Not adapted: Combat on the global server (disabled in code), penguin purchases (Chinese only).

Blocked by the test account, not by language: Automaton Tower, Rift and the Event
tab are locked, so no screens exist to build templates from. They stay disabled for English in code on purpose. The
dated event modules (Alencia, Huche shop, Meirin, E7WC, Chun, ...) belong to past Chinese-client events.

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

