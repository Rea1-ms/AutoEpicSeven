"""Read tower stamina and verify the leaf-only refill dialog."""

from __future__ import annotations

import re
from dataclasses import dataclass

import cv2
import numpy as np

from module.base.utils import area_offset, crop
from module.ocr.ocr import Ocr
from tasks.automaton_tower.assets.assets_automaton_tower_refill import (
    OCR_TOWER_FLOOR_STAMINA as FLOOR_STAMINA,
    OCR_TOWER_LEAF_BALANCE as LEAF_BALANCE,
    TOWER_REFILL_BUY as REFILL_BUY,
    TOWER_REFILL_LEAF_GLOW,
    TOWER_REFILL_SELECT_LEAF as REFILL_SELECT_LEAF,
    TOWER_REFILL_SKYSTONE,
    TOWER_REFILL_SKYSTONE_GLOW,
    TOWER_REFILL_STAMINA,
)
from tasks.knights.assets.assets_knights_world_boss_entry_resources import (
    WORLD_BOSS_NO_STAMINA,
    WORLD_BOSS_STAMINA_CANCEL,
)

LEAF_STAMINA = 80


@dataclass(frozen=True)
class FloorStamina:
    cost: int
    current: int

    @classmethod
    def from_text(cls, text: str) -> FloorStamina | None:
        match = re.fullmatch(r"([1-9][0-9]{0,2})\s*/\s*([0-9]{1,5})", text.strip())
        if match is None:
            return None
        return cls(int(match[1]), int(match[2]))


class TowerStaminaOcr(Ocr):
    def read_at(self, image, offset):
        # Crop the field, not the anchor's click target. Padding a clipped
        # counter could turn a partial digit string into a plausible balance.
        x1, y1, x2, y2 = area_offset(self.button.area, offset)
        if not (0 <= x1 < x2 <= image.shape[1] and 0 <= y1 < y2 <= image.shape[0]):
            return ""
        field = image[y1:y2, x1:x2]
        if not field.any(axis=(0, 2)).all() or not field.any(axis=(1, 2)).all():
            return ""
        return self.ocr_single_line(field, direct_ocr=True).strip()

    def pre_process(self, image):
        if self.button is LEAF_BALANCE:
            visible = image[:, :, 1] >= 130
        elif self.button is FLOOR_STAMINA:
            red, green, blue = np.moveaxis(image.astype(np.int16), -1, 0)
            visible = (red >= 155) & (green >= 120) & (red - blue >= 60)
        else:
            visible = image.min(axis=2) >= 178
        mask = visible.astype(np.uint8) * 255
        enlarged = cv2.resize(mask, None, fx=3, fy=3, interpolation=cv2.INTER_NEAREST)
        return cv2.cvtColor(enlarged, cv2.COLOR_GRAY2RGB)


def _edge_glow(edge: np.ndarray) -> bool | None:
    if not edge.any(axis=2).all():
        return None
    red, green, blue = np.moveaxis(edge, -1, 0)
    gold = (red >= 180) & (green >= 170) & (blue >= 80) & (red > blue)
    if np.any(gold.mean(axis=0) >= 0.8):
        return True
    if red.max() < 100:
        return False
    return None


def refill_selection(image: np.ndarray) -> str | None:
    if image.shape[:2] != (720, 1280):
        return None
    # Both currencies share the green button. Match the dialog, both actions
    # and both options on THIS frame before interpreting either gold edge.
    # Each match updates its own button offset; never reuse a failed match.
    controls = (WORLD_BOSS_NO_STAMINA, WORLD_BOSS_STAMINA_CANCEL, REFILL_BUY,
                REFILL_SELECT_LEAF, TOWER_REFILL_STAMINA, TOWER_REFILL_SKYSTONE)
    if not all(asset.match_template_color(image, threshold=30) for asset in controls):
        return None
    offset = REFILL_SELECT_LEAF.button_offset
    if any(abs(a - b) > 2 for asset in controls for a, b in zip(asset.button_offset, offset)):
        return None
    left = _edge_glow(crop(image, area_offset(TOWER_REFILL_LEAF_GLOW.area, offset), copy=False))
    right = _edge_glow(crop(image, area_offset(
        TOWER_REFILL_SKYSTONE_GLOW.area, TOWER_REFILL_SKYSTONE.button_offset,
    ), copy=False))
    if left is True and right is False:
        return "leaf"
    if right is True and left is False:
        return "skystone"
    return None


def read_leaf_balance(image: np.ndarray, lang: str, *, offset=None) -> int | None:
    if offset is None:
        if refill_selection(image) is None:
            return None
        offset = REFILL_SELECT_LEAF.button_offset
    text = TowerStaminaOcr(LEAF_BALANCE, lang=lang).read_at(image, offset)
    match = re.fullmatch(r"持有\s*[:：]\s*([0-9]{1,6})", text)
    return int(match[1]) if match is not None else None
