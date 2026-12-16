"""Read and estimate the strength of real opponents shown in Arena → Opponents.

The opponent list shows up to four defence heroes per player and their visible
level badges (1–60).  There is no reliable opponent CP on this list, so the
estimate below is deliberately simple and transparent: it compares the sum of
the visible hero levels with a full four-hero level-60 team.  It is a heuristic
for choosing a safer opponent, not a prediction of the battle result.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from types import SimpleNamespace

import cv2

from module.ocr.ocr import Ocr
from tasks.arena.assets.assets_arena_real_opponents import OCR_ARENA_RATING, OCR_TEAM_CP


# Screen regions in the 1280×720 client. Text region includes the name and
# points columns; the level region contains only the hero portraits/badges.
TEXT_READ_AREA = (385, 170, 940, 540)
LEVEL_READ_AREA = (560, 170, 940, 540)
LEVEL_OCR_SCALE = 2.0
ROW_BANDS = ((170, 298), (298, 430), (430, 540))
FULL_TEAM_LEVEL_SUM = 4 * 60


@dataclass(frozen=True)
class RealOpponent:
    index: int
    name: str
    points: int | None
    levels: tuple[int, ...]
    win_chance: int


def _row_index(y: float) -> int | None:
    for index, (top, bottom) in enumerate(ROW_BANDS):
        if top <= y < bottom:
            return index
    return None


def estimate_win_chance(levels) -> int:
    """Return a 0–100 heuristic from visible hero levels (1–60)."""
    values = [int(level) for level in levels if 1 <= int(level) <= 60]
    if not values:
        return 0
    strength = sum(values) / FULL_TEAM_LEVEL_SUM
    return max(0, min(100, int(round(100.0 * (1.0 - strength)))))


def parse_real_opponents(text_results, level_results) -> tuple[RealOpponent, ...]:
    """Build the three opponent rows from OCR results, failing closed.

    Returns an empty tuple when any of the three rows has no readable hero
    levels or an impossible badge count.  A partial/unknown list must never
    authorize a real-opponent battle.
    """
    levels_by_row: dict[int, list[tuple[float, int]]] = {}
    for result in level_results:
        text = re.sub(r"\D", "", str(getattr(result, "ocr_text", "")))
        if len(text) not in (1, 2):
            continue
        level = int(text)
        if not 1 <= level <= 60:
            continue
        try:
            score = float(getattr(result, "score", 1.0))
        except (TypeError, ValueError):
            score = 1.0
        if score < 0.5:
            continue
        left, top, right, bottom = result.box
        row = _row_index((top + bottom) / 2)
        if row is None:
            continue
        center_x = (left + right) / 2
        levels_by_row.setdefault(row, []).append((center_x, level))

    levels: dict[int, tuple[int, ...]] = {}
    for row, entries in levels_by_row.items():
        entries.sort(key=lambda item: item[0])
        if 1 <= len(entries) <= 4:
            levels[row] = tuple(level for _, level in entries)
    if set(levels) != {0, 1, 2}:
        return ()

    names: dict[int, tuple[str, float]] = {}
    points: dict[int, int] = {}
    for result in text_results:
        text = str(getattr(result, "ocr_text", "")).strip()
        if not text:
            continue
        left, top, right, bottom = result.box
        row = _row_index((top + bottom) / 2)
        if row is None:
            continue
        points_match = re.search(r"(\d[\d.,]*)\s*pts", text.lower())
        if points_match:
            digits = re.sub(r"\D", "", points_match.group(1))
            if digits and len(digits) <= 8:
                points[row] = int(digits)
            continue
        if (left + right) / 2 < 555 and len(text) >= 2:
            score = float(getattr(result, "score", 0.0) or 0.0)
            if row not in names or score > names[row][1]:
                names[row] = (text, score)

    opponents = []
    for row in range(3):
        hero_levels = levels[row]
        opponents.append(
            RealOpponent(
                index=row,
                name=names.get(row, (f"Opponent {row + 1}",))[0],
                points=points.get(row),
                levels=hero_levels,
                win_chance=estimate_win_chance(hero_levels),
            )
        )
    return tuple(opponents)


def read_real_opponents(image, lang: str = "en") -> tuple[RealOpponent, ...]:
    """OCR the real-opponent list from a 1280×720 RGB screenshot."""
    text_region = SimpleNamespace(area=TEXT_READ_AREA, name="ArenaRealOpponentText")
    text_results = Ocr(text_region, lang=lang, name="ArenaRealOpponentText").detect_and_ocr(
        image
    )

    left, top, right, bottom = LEVEL_READ_AREA
    level_crop = image[top:bottom, left:right]
    if level_crop.size == 0:
        return ()
    scaled = cv2.resize(
        level_crop,
        None,
        fx=LEVEL_OCR_SCALE,
        fy=LEVEL_OCR_SCALE,
        interpolation=cv2.INTER_CUBIC,
    )
    region = SimpleNamespace(
        area=(0, 0, scaled.shape[1], scaled.shape[0]), name="ArenaRealOpponentLevels"
    )
    raw_levels = Ocr(region, lang=lang, name="ArenaRealOpponentLevels").detect_and_ocr(
        scaled, direct_ocr=True
    )
    level_results = []
    for result in raw_levels:
        x0, y0, x1, y1 = result.box
        level_results.append(
            SimpleNamespace(
                ocr_text=result.ocr_text,
                score=result.score,
                box=(
                    left + x0 / LEVEL_OCR_SCALE,
                    top + y0 / LEVEL_OCR_SCALE,
                    left + x1 / LEVEL_OCR_SCALE,
                    top + y1 / LEVEL_OCR_SCALE,
                ),
            )
        )
    return parse_real_opponents(text_results, level_results)


def choose_best_opponent(
    opponents: tuple[RealOpponent, ...], min_win_chance: int
) -> RealOpponent | None:
    """Return the weakest readable opponent if its estimate meets the threshold."""
    if not opponents:
        return None
    best = sorted(
        opponents,
        key=lambda opponent: (-opponent.win_chance, len(opponent.levels), opponent.index),
    )[0]
    if best.win_chance < min_win_chance:
        return None
    return best


def _first_integer(text: str) -> int | None:
    digits = re.sub(r"\D", "", text or "")
    if not digits or len(digits) > 9:
        return None
    return int(digits)


def parse_arena_rating(text: str) -> int | None:
    """Parse the current Arena rating from e.g. ``3,004/3,200``."""
    match = re.search(r"(\d[\d,.\s]*)\s*/\s*(\d[\d,.\s]*)", text or "")
    if not match:
        return None
    value = _first_integer(match.group(1))
    if value is None:
        return None
    return value


def read_arena_rating(image, lang: str = "en") -> int | None:
    """Read the left-panel Arena rating shown on the Opponents list."""
    text = Ocr(OCR_ARENA_RATING, lang=lang, name="ArenaRating").ocr_single_line(image)
    return parse_arena_rating(text)


def read_team_cp(image, lang: str = "en") -> int | None:
    """Read our selected team's CP from the battle preparation screen."""
    text = Ocr(OCR_TEAM_CP, lang=lang, name="ArenaTeamCP").ocr_single_line(image)
    return _first_integer(text)


def infer_arena_outcome(
    rating_before: int | None, rating_after: int | None
) -> str:
    """Infer win/loss from the rating change caused by a completed Arena fight."""
    if rating_before is None or rating_after is None:
        return "unknown"
    if rating_after > rating_before:
        return "win"
    if rating_after < rating_before:
        return "loss"
    return "unknown"
