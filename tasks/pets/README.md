# Pets — adoption and automatic release

`Pets` opens Pet House, checks free adoption once per day, and can free space
when the pet pack is full.

## Automatic release

Pet House → **Release** → **Auto Select Target Settings** can select only
**level 1** pets. The filters are grades S/A/B/C/D and the independent
`Do not include Special Pets` switch. Closing the settings popup applies the
filters and selects all matching pets. **Release** then requires a destructive
confirmation and pays Gold + Crystals of Memories; the released pets cannot
be restored.

New settings under `Pets.Pets`:

- `AutoReleaseLowGrade` — default `false` in the template. When enabled, a
  full pack is cleared with Auto Select before free adoption; if no room can
  be freed, adoption is skipped and delayed to the next server day instead
  of stopping the whole bot.
- `ReleaseGradeS`, `ReleaseGradeA`, `ReleaseGradeB` — default `false`.
- `ReleaseGradeC`, `ReleaseGradeD` — default `true`.
- `IncludeSpecialPets` — default `false`: the game's `Do not include Special
  Pets` checkbox is kept checked.

The release flow is implemented for `global_en` only. Other languages keep
their previous behaviour. The task never releases pets outside the configured
grades, never releases above level 1, and only runs release when the pack is
full.

## Verification

Manual live release of eight Lv.1 C/D pets changed the pack from 30/30 to
22/30 and paid 8,000 Gold + 8 Crystals of Memories. The automated zero-target
path was run live at 22/30 (settings applied, `Selected Pet(s): 0`, returned
to Pet House); `Pets.run()` was also verified through the scheduler on the
same build. Fixtures live in `tests/fixtures/global_en/pets_*.png`;
`tests/global_en/test_pets_release.py` covers the templates, checkbox state,
pack/selected OCR, config and localization.
