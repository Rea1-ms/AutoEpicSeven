# GoldenDestiny — free daily summon

English-client event module. From the lobby it opens **Golden Destiny**, reads
the bottom-right summon button with OCR, and presses it only while the label
is `Free` (`Fre sumon` is accepted from OCR). After the free summon the same
button shows a numeric price (for example `50 Summon x1`); this task never
presses that paid state.

## Flow and safety

- Language gate: runs only for `global_en`.
- No event tokens are spent. The free button is read again after clicking and
  the task waits until its paid state stays visible before reporting success.
- If the button already shows a numeric price, the free daily summon is
  treated as already used; nothing is pressed and the task sleeps until the
  next server update.
- Unreadable button state, missing entry or unconfirmed summon schedule a
  30-minute retry.
- Only the lobby entry and the top-left Back button are used; no shop or paid
  offer is opened.

## Configuration

Available under **Daily → Golden Destiny: free summon**:

- `Scheduler.Enable` (default `false` in new profiles)
- `GoldenDestiny.ClaimFreeSummon` (default `true`)

## Captured UI and verification

Fixtures: `tests/fixtures/global_en/golden_destiny_available.png` (Free Summon
button) and `golden_destiny_used.png` (after use, numeric price). During manual
exploration the free summon was consumed and the live state changed from
`Free Summon x1` / `0/25` to `50 Summon x1` / `1/25`. The automated live run
verified lobby entry, page detection, OCR of the paid state, Back navigation
and the next-day delay. Clicking the free state is covered by OCR/template
tests and the observed manual state transition; a new daily free summon was
not available until reset.
