"""Positive occupancy checks for the five monthly deposit slots."""

import cv2
import numpy as np

from module.base.utils import area_offset, area_pad, area_size, crop
from tasks.sanctuary.assets.assets_sanctuary_heart_of_eulerbis import (
    CURRENT_REWARD_ITEM,
    CUSTODY,
    DEPOSIT_REWARD_ITEM,
    DEPOSIT_REWARD_TIER_A,
    DEPOSIT_REWARD_TIER_B,
    DEPOSIT_REWARD_TIER_S,
)

DEPOSIT_SLOT_COUNT = 5


def _monthly_frame(image) -> bool:
    return isinstance(image, np.ndarray) and image.shape == (720, 1280, 3) and image.dtype == np.uint8


def is_custody_disabled(image) -> bool:
    """Recognize the grey custody icon, including on a darker sanctuary background."""
    if not _monthly_frame(image):
        return False
    left, top, right, bottom = CUSTODY.area
    icon = image[top:bottom, left:right]
    # The green channel of the glyph is 64–78 when disabled, about 160 when
    # enabled and 24 beneath the confirmation overlay on the captured pages.
    if not 55 <= np.percentile(icon[:, :, 1], 90) <= 100:
        return False
    return CUSTODY.match_template(image)


def _slot_icon(image, slot: int, margin: int = 0):
    # The band spans the first through last item, not five whole cells.
    # Interpolate the four intervals between right edges, including gutters.
    first = DEPOSIT_REWARD_ITEM.area
    span = DEPOSIT_REWARD_ITEM.search[2] - first[2]
    offset = round(slot * span / (DEPOSIT_SLOT_COUNT - 1))
    return crop(image, area_offset(area_pad(first, -margin), (offset, 0)), copy=False)


def current_reward_icon_similarity(previous_image, current_image) -> float | None:
    """Compare the two candidate pedestals; return no score for an unreadable icon."""
    if not _monthly_frame(previous_image) or not _monthly_frame(current_image):
        return None
    # Compare the inset square artwork, excluding the extra quantity footer.
    left, top, right, _ = CURRENT_REWARD_ITEM.area
    artwork = area_pad((left, top, right, top + right - left), 4)
    previous = crop(previous_image, artwork, copy=False)
    current = crop(current_image, artwork, copy=False)
    for icon in (previous, current):
        gray = cv2.cvtColor(icon, cv2.COLOR_RGB2GRAY)
        if gray.std() < 22 or cv2.Laplacian(gray, cv2.CV_32F).std() < 12:
            return None
    scores = cv2.matchTemplate(current, previous[2:-2, 2:-2], cv2.TM_CCOEFF_NORMED)
    return max(0.0, min(1.0, float(scores.max())))


def _printed_digits(strength):
    """Locate separate glyphs; a few gold pixels on the embossed border are common."""
    mask = np.uint8(strength > 155)
    _, labels, boxes, _ = cv2.connectedComponentsWithStats(mask)
    digits = []
    for index, (x, y, w, h, area) in enumerate(boxes[1:], 1):
        if h < 5 or area < 7:
            continue
        glyph = (labels[y:y + h, x:x + w] == index).astype(np.uint8)
        contours, hierarchy = cv2.findContours(glyph, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
        holes = sum(cv2.contourArea(c) >= 3 and row[3] >= 0 for c, row in zip(contours, hierarchy[0]))
        digits.append((x, y, w, h, holes))
    return sorted(digits, key=lambda digit: digit[0])


def _same_printed_digits(left, right):
    expected, observed = _printed_digits(left), _printed_digits(right)
    if len(expected) != len(observed):
        return False
    if not expected:
        # Enough ink for a digit but no legible strokes is an unknown label.
        return np.count_nonzero(left > 155) < 12 and np.count_nonzero(right > 155) < 12
    # Retain antialiasing and align the strokes within one native pixel.
    # Independently drawn 50s can be a half-pixel apart at the two UI sizes.
    inks = [np.pad(np.clip((s.astype(np.float32) - 110) / 120, 0, 1), 3) for s in (left, right)]
    for first, second in zip(expected, observed):
        x, y, w, h, holes = first
        sx, sy, sw, sh, other_holes = second
        if any(abs(a - b) > 2 for a, b in zip(first[:4], second[:4])) or holes != other_holes:
            return False
        x1, y1 = min(x, sx) + 1, min(y, sy) + 1
        x2, y2 = max(x + w, sx + sw) + 5, max(y + h, sy + sh) + 5
        a, b = [cv2.resize(ink[y1:y2, x1:x2], None, fx=2, fy=2) for ink in inks]
        if cv2.matchTemplate(np.pad(a, 2), b, cv2.TM_CCOEFF_NORMED).max() < 0.92:
            return False
    return True


def _level_ink(icon):
    # Gold numerals in the top left, distinct from white quantity text below.
    red, green, blue = cv2.split(icon[4:15, 3:24].astype(np.int16))
    return np.minimum(np.minimum(red - 20, green + 15), (green - blue) * 4)


def _reward_icon_matches(reference, slot_window) -> bool:
    """Compare icon artwork and any overlaid quantity at the same alignment."""
    height, width = reference.shape[:2]
    artwork = reference[2:width - 2, 2:-2]
    # A dim overlay or empty background can still correlate well with itself.
    if cv2.cvtColor(artwork, cv2.COLOR_RGB2GRAY).std() < 18:
        return False
    # Leave two pixels around the art so a shifted match has a full icon left
    # in the search window, including the quantity underneath the artwork.
    search = slot_window[2:-(height - width + 2), 2:-2]
    scores = cv2.matchTemplate(search, artwork, cv2.TM_CCOEFF_NORMED)
    _, similarity, _, (x, y) = cv2.minMaxLoc(scores)
    if similarity < 0.92:
        return False
    matched = slot_window[y:y + height, x:x + width]
    if cv2.absdiff(artwork, matched[2:width - 2, 2:-2]).mean() > 16:
        return False
    # A shared tens digit must not hide a different units digit, and equipment
    # artwork alone cannot vouch for an obscured or changed level badge.
    return (_same_printed_digits(reference[48:65, 14:46].min(axis=2), matched[48:65, 14:46].min(axis=2))
            and _same_printed_digits(_level_ink(reference), _level_ink(matched)))


def match_duplicate_reward_slot(image, current_tier: str | None, deposit_tiers: tuple[str | None, ...]) -> int | None:
    """Return the matching physical slot using positive tier and item evidence."""
    if current_tier not in ('S', 'A', 'B') or len(deposit_tiers) != DEPOSIT_SLOT_COUNT:
        return None
    if current_tier not in deposit_tiers or not _monthly_frame(image):
        return None
    # Both item regions include the quantity; neither includes the tier row.
    candidate = cv2.resize(crop(image, CURRENT_REWARD_ITEM.area, copy=False),
                           area_size(DEPOSIT_REWARD_ITEM.area), interpolation=cv2.INTER_AREA)
    for slot, tier in enumerate(deposit_tiers):
        if tier == current_tier and _reward_icon_matches(candidate, _slot_icon(image, slot, margin=2)):
            return slot
    return None


def reward_icon_unchanged(previous_image, current_image, slot: int) -> bool:
    """Verify that the same stored item is visible in this slot across frames."""
    if not 0 <= slot < DEPOSIT_SLOT_COUNT or not _monthly_frame(previous_image) or not _monthly_frame(current_image):
        return False
    return _reward_icon_matches(_slot_icon(previous_image, slot), _slot_icon(current_image, slot, margin=2))


def deposit_tiers_increased(before: tuple[str | None, ...], after: tuple[str | None, ...]) -> bool:
    """Confirm one new known reward without losing or replacing existing slots."""
    if len(before) != DEPOSIT_SLOT_COUNT or len(after) != DEPOSIT_SLOT_COUNT:
        return False
    known_tiers = ('S', 'A', 'B')
    before_count = sum(tier in known_tiers for tier in before)
    after_count = sum(tier in known_tiers for tier in after)
    # Unknown slots are not assumed empty. This is only a post-click change
    # check, after the ordinary free-slot marker authorized custody. Preserve
    # every previously recognized slot so missing/reclassified old rewards do
    # not combine with an unrelated match to create a false storage receipt.
    return after_count == before_count + 1 and all(
        previous is None or previous == current for previous, current in zip(before, after)
    )


def match_deposit_tiers(image) -> tuple[str | None, ...]:
    """Recognize one known tier per physical slot, not a raw template hit count."""
    left, _, right, _ = DEPOSIT_REWARD_TIER_S.search
    slot_width = (right - left) / DEPOSIT_SLOT_COUNT
    slots = [set() for _ in range(DEPOSIT_SLOT_COUNT)]
    for tier, asset in (
        ("S", DEPOSIT_REWARD_TIER_S),
        ("A", DEPOSIT_REWARD_TIER_A),
        ("B", DEPOSIT_REWARD_TIER_B),
    ):
        for match in asset.match_multi_template(image, similarity=0.85, threshold=20):
            center_x = (match.area[0] + match.area[2]) / 2
            slot = int((center_x - left) // slot_width)
            if not 0 <= slot < DEPOSIT_SLOT_COUNT:
                continue
            expected_center = left + (slot + 0.5) * slot_width
            if abs(center_x - expected_center) <= slot_width / 4:
                slots[slot].add(tier)

    # All five different slots must have positive evidence in this screenshot.
    # Repeated matches in one slot never fill another slot. Wide templates
    # include the space beside the letter so an uncollected SS/SSS label is not
    # intentionally treated as several S labels. Unknown or conflicting tiers
    # remain unknown; absence of a known tier never proves a free slot.
    return tuple(next(iter(tiers)) if len(tiers) == 1 else None for tiers in slots)
