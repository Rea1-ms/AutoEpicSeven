"""Read the five difficulty rows before starting a fresh tower run."""

import re

from module.base.button import ClickButton
from module.base.utils import crop
from module.ocr.ocr import Ocr
from tasks.automaton_tower.assets.assets_automaton_tower_entry import (
    TOWER_DIFFICULTY_CHECK,
)

STAGE_ROWS = tuple(ClickButton((1080, 191 + i * 80, 1158, 214 + i * 80), name=f"TOWER_STAGE_{i + 1}")
                   for i in range(5))
STATUS_AREAS = tuple((1078, 218 + i * 80, 1160, 245 + i * 80) for i in range(5))
BADGE_AREA = (806, 218, 930, 253)
CONFIRM_TITLE_AREA = (484, 195, 799, 238)


def _stage_number(text):
    match = re.fullmatch(r"第([1-5])阶段", "".join(text.split()))
    return int(match[1]) if match else None


class TowerDifficultyOcr(Ocr):
    def __init__(self, lang):
        super().__init__(TOWER_DIFFICULTY_CHECK, lang=lang, name="TowerDifficulty")

    def read(self, image, difficulty):
        """Return selected and requested stages, with zero for a proven lock."""
        badge = crop(image, BADGE_AREA, copy=False)
        crops = [crop(image, button.area, copy=False) for button in STAGE_ROWS]
        crops.extend(crop(image, area, copy=False) for area in STATUS_AREAS)
        rows = self.ocr_multi_lines([badge, *crops])
        selected = _stage_number(rows[0][0])
        stages = tuple(_stage_number(text) if score >= 0.8 else None for text, score in rows[1:6])
        if selected is None or stages != (1, 2, 3, 4, 5):
            return None

        states = tuple("".join(text.split()).lstrip("√✓") if score >= 0.75 else ""
                       for text, score in rows[6:])
        unlocked = ("可进行", "征服")
        if difficulty != "highest":
            target = int(difficulty)
            if states[target - 1] in unlocked:
                return selected, target
            return (selected, 0) if states[target - 1] == "锁定" else None

        # Choose a lower stage only after positively seeing every higher
        # stage locked. An unread row can still be the highest unlocked.
        for stage in range(5, 0, -1):
            state = states[stage - 1]
            if state in unlocked:
                return selected, stage
            if state != "锁定":
                return None
        return selected, 0

    def read_confirmation(self, image):
        text = self.ocr_single_line(crop(image, CONFIRM_TITLE_AREA, copy=False), direct_ocr=True)
        return _stage_number(text.strip().removeprefix("欧多马顿塔"))
