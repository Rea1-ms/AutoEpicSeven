"""First-layer screenshot protection. Only the returned copy may leave the process."""

from dataclasses import dataclass

import cv2
import numpy as np

from module.base.button import match_template
from module.base.utils import crop
from module.exception import ScriptError
from tasks.activity.assets.assets_activity_artena_forge import ARTENA_CHECK
from tasks.arena.assets.assets_arena import BATTLE_START, NPC_COMBAT_ENTRY
from tasks.base.assets.assets_base_page import (
    MAIN_GOTO_COMBAT,
    MAIN_GOTO_EPISODE,
    MAIN_GOTO_SANCTUARY,
)
from tasks.base.assets.assets_base_popup import (
    NETWORK_ERROR_ABNORMAL,
    NETWORK_ERROR_DISCONNECT,
)
from tasks.base.assets.assets_base_privacy import (
    ARENA_ATTACKER,
    ARENA_DEFENDER,
    ARENA_DEFENDER_NAME,
    ARENA_ROSTER,
    CHAT_SEARCH,
    DISCONNECT_DIALOG,
    GUILD_BULLETIN,
    GUILD_CHAMPION,
    GUILD_CHAT,
    GUILD_CHAT_BODY,
    GUILD_CHAT_END,
    GUILD_CHAT_LINE,
    GUILD_CHAT_TIP,
    GUILD_CREST,
    GUILD_HEADER,
    GUILD_HONOURS,
    GUILD_MEMBERS,
    GUILD_MESSAGE,
    GUILD_NAME,
    GUILD_SENDER,
    GUILD_WAR_TEAMS,
    LOBBY_IDENTITY,
    LOGIN_ACCOUNT,
    PROFILE_CARD,
    PROFILE_CHAT,
    PROFILE_CLOSE,
    PROFILE_EYE,
    PROFILE_FRAME,
    PROFILE_IDENTITY,
    PROFILE_SECOND_EYE,
    PROFILE_SIGNATURE,
    SHOP_ACCOUNT,
    SHOP_CHAT,
)
from tasks.base.assets.assets_base_privacy_check import (
    CHAT_LINE_CAP,
    GUILD_CHAMPION_TITLE,
    GUILD_HONOURS_TITLE,
    HEALTH_TITLE,
    NPC_LIST_TITLE,
    NPC_REWARD,
    PATCH_TITLE,
    SUPPORT_TITLE,
    TITLE_LOGO,
    UPGRADE_TITLE,
)
from tasks.dimensional_exploration.assets import (
    assets_dimensional_exploration as exploration,
)
from tasks.dungeon.assets.assets_dungeon_episode_battle import (
    EPISODE_BATTLE_CONTROLS_CHECK,
)
from tasks.equipment_reroll.assets.assets_equipment_reroll import (
    EQUIPMENT_REROLL_CHECK,
    EQUIPMENT_REROLL_REPLACE_CHECK,
)
from tasks.knights.assets.assets_knights_shop_entries import SHOP_CHECK
from tasks.login.assets.assets_login import (
    GAME_UPGRADE_AVAILABLE,
    LOGIN_AGE_RATING,
    OCR_LOGIN_START,
)
from tasks.login.assets.assets_login_popup import LOGIN_NETWORK_ERROR_10001, LOGIN_NETWORK_ERROR_10002
from tasks.login.assets.assets_login_update import (
    CLIENT_DOWNLOADING,
    PATCH_CHECKING,
    PATCH_DOWNLOADING,
)
from tasks.sanctuary.assets.assets_sanctuary_buy_penguins import (
    PENGUIN_PURCHASE_CHECK,
    PENGUIN_REWARD_CHECK,
    PENGUIN_SHOP_CHECK,
)
from tasks.sanctuary.assets.assets_sanctuary_heart_of_eulerbis import PURIFY
from tasks.secret_shop.assets.assets_secret_shop import BUY_BOTTOM, REFRESH


class Withheld(ValueError):
    """Public reason code, never text or a path from the source."""


@dataclass(frozen=True)
class Export:
    image: np.ndarray
    scene: str
    masks: tuple[tuple[str, tuple[int, int, int, int]], ...]


_LOGIN = (TITLE_LOGO, LOGIN_AGE_RATING, OCR_LOGIN_START, PATCH_TITLE, PATCH_CHECKING,
          PATCH_DOWNLOADING, HEALTH_TITLE, UPGRADE_TITLE, CLIENT_DOWNLOADING,
          GAME_UPGRADE_AVAILABLE, LOGIN_NETWORK_ERROR_10001, LOGIN_NETWORK_ERROR_10002)
_GUILD_BACKGROUND = (GUILD_HEADER, GUILD_CREST, GUILD_NAME, GUILD_BULLETIN,
                     GUILD_SENDER, GUILD_MESSAGE, GUILD_CHAT, GUILD_CHAT_TIP)
_SUPPORT = (*_GUILD_BACKGROUND, GUILD_CHAT_BODY, GUILD_CHAT_END, GUILD_CHAT_LINE, GUILD_MEMBERS)


def _matches(gray, check, *, fixed=False):
    # Matching a ButtonWrapper updates the live task's click offset and language
    # selection. Use the same search windows without touching either. An offline
    # batch can contain both Chinese clients, even in adjacent frames.
    if isinstance(check, (tuple, list)):
        return any(_matches(gray, part, fixed=fixed) for part in check)
    return any(match_template(crop(gray, button.area if fixed else button.search, copy=False),
                              button.image_luma, similarity=0.9)
               for button in check.iter_buttons())


def _profile(gray):
    # The editor has no fixed title. Identify the paired visibility controls,
    # light signature field and close cross, never the customizable card itself.
    # The lobby shortcuts remain visible through the editor. Even a partial
    # rim must block fallback to that background when a control disappears.
    frame = crop(gray, PROFILE_FRAME.area, copy=False)
    sides = (frame[:7, 20:-20], frame[-7:, 20:-20],
             frame[20:-20, :8].T, frame[20:-20, -9:].T)
    rims = sum(np.mean((s.max(0) > 100) & (s.min(0) < 90)) > .85 for s in sides)
    signature = np.mean(crop(gray, PROFILE_SIGNATURE.area, copy=False) > 185) >= .65
    # A horizontal cut can leave only the top edge above the exposed card.
    if not rims and not signature:
        return False
    close = crop(gray, PROFILE_CLOSE.area, copy=False) > 85
    cross = close.mean() <= .8 and min(close.trace(), np.fliplr(close).trace()) >= 9
    eye = crop(gray, PROFILE_EYE.area, copy=False)
    other = crop(gray, PROFILE_SECOND_EYE.area, copy=False)
    # A light signature field on its own also matches the forge upgrade sheet.
    icons = all(.05 < np.mean(icon > 80) < .5 for icon in (eye, other)) and match_template(other, eye)
    if rims == 4 and signature and icons and cross:
        return True
    if rims or (signature and (cross or icons)):
        raise Withheld('panel')
    return False


def _bubble_edges(band, x, y, r, b, contrast):
    # Sample straight edges away from the rounded corners. A forge sheet
    # has a bright heading too, but no matching lower and side boundaries.
    sides = band[y + 10:b - 10]
    base = band[:, x + 18:r - 18]
    return min(sides[:, x + 1:x + 4].mean() - sides[:, x - 4:x - 1].mean(),
               sides[:, r - 4:r - 1].mean() - sides[:, r + 1:r + 4].mean(),
               base[b - 6:b - 3].mean() - base[b + 1:b + 4].mean()) >= contrast / 3


def _line_start(window, cap):
    # Match the direction, not the strength, of the two gradients. The
    # rounded end survives fading even when the underlying art is brighter.
    def gradient(image, axis):
        delta = np.diff(image, axis=axis)
        return np.sign(delta, out=delta)

    patch = window.astype(np.float32)
    template = cap.astype(np.float32)
    positions = []
    for axis in (0, 1):
        scores = cv2.matchTemplate(gradient(patch, axis), gradient(template, axis), cv2.TM_CCOEFF_NORMED)
        _, peak, _, (x, _) = cv2.minMaxLoc(scores)
        if peak <= 0:
            break
        positions.append(x)
    if len(positions) == 2 and positions[0] == positions[1]:
        return positions[0]
    # A square-ended panel has a straight step all the way down the side.
    step = cv2.subtract(window[:, 1:], window[:, :-1]).min(axis=0)
    if not step.any():
        raise Withheld('panel')
    return int(step.argmax()) + 1


def _chat_line(band, scene):
    # Use the paired edges to confirm a line, not to choose where to paint.
    # The first window with enough edge pixels may also contain a portrait.
    cap = CHAT_LINE_CAP.buttons[0]
    height = cap.area[3] - cap.area[1]
    rise = cv2.subtract(band[1:21], band[:20])
    for row in np.flatnonzero((rise[:, -110:-46] >= 8).sum(axis=1) >= 40):
        y = int(row) + 1
        b = y + height
        fall = cv2.subtract(band[b - 1:b], band[b:b + 1])[0]
        upper = rise[row] >= 8
        lower = fall >= 4
        # Require both edges in the same 64 px segment. Then include the
        # earliest edge, even where the background obscures its counterpart.
        edges = np.stack((upper & lower, upper | lower), dtype=np.uint8)
        paired, extent = cv2.boxFilter(edges, -1, (64, 1), anchor=(0, 0), normalize=False,
                                       borderType=cv2.BORDER_CONSTANT) >= 48
        if not paired.any():
            continue
        x = int(extent.argmax())
        r = band.shape[1] - 16
        if r - x < 64:
            raise Withheld('panel')
        # Solid panels and smooth gradients lack the dark strokes inside.
        body = band[y + 4:b - 4, x + 20:r - 20]
        if cv2.morphologyEx(body, cv2.MORPH_BLACKHAT, None).max() < 4:
            continue
        # The profile may hide the cap, leaving only the already masked
        # right strip. Its navigation is not part of the message.
        if scene == 'owner_profile' and CHAT_SEARCH.area[0] + x + 16 >= PROFILE_CHAT.area[0]:
            return None
        x += _line_start(band[y:b, x:x + 64], cap.image_luma)
        # Include the six-pixel tail and at most two antialiased pixels.
        return max(0, x - 1), max(0, y - 6), r + 2, b + 2
    return None


def _chat(gray, scene):
    left, top, right, bottom = CHAT_SEARCH.area
    band = gray[top:bottom, left:right]
    line = _chat_line(band, scene)
    if line:
        x, y, r, b = line
        return left + x, top + y, left + r, top + b
    # Wrapped messages have variable height. Check the full perimeter.
    # Even the shortest bubble crosses this strip. Its own rising edge
    # tracks fades and modal scrims independently of toolbar highlights.
    levels = band[:22, -110:-40].mean(axis=1)
    rise = levels[2:] - levels[:-2]
    edge = int(rise.argmax())
    if rise[edge] < 8:
        return None
    threshold = min(220, int(levels[edge + 2] * .9))
    bright = cv2.morphologyEx(cv2.inRange(band, threshold, 255), cv2.MORPH_OPEN, None)
    for x, y, w, h, size in cv2.connectedComponentsWithStats(bright)[2][1:]:
        r, b = x + w, y + h
        if not (0 < y <= 20 and r >= band.shape[1] - 40 and w >= 110 and h >= 26 and size > w * h * .35):
            continue
        if r == band.shape[1] and b == band.shape[0]:
            # Unbounded background artwork, not an enclosed message.
            continue
        if x < 4 or r > band.shape[1] - 2 or b > band.shape[0] - 4:
            raise Withheld('panel')
        # Exclude solid light panels without a glyph or icon inside.
        if band[y + 5:b - 5, x + 5:r - 5].min() >= threshold:
            continue
        if not _bubble_edges(band, x, y, r, b, rise[edge]):
            continue
        area = (left + int(x) - 2, top + max(0, int(y) - 2), left + int(r) + 2, top + int(b) + 2)
        if scene == 'owner_profile':
            # The fixed strip already covers the exposed part of a short
            # message. Do not extend its padding into the toolbar above.
            start, edge_y, _, stop = PROFILE_CHAT.area
            if area[0] >= start and top + y >= edge_y and area[3] <= stop:
                return None
        return area
    return None


def _layers(gray):
    # Defer importing the route graph until the caller has selected a server.
    # Navigation itself is not read-only: it may click popups or take new frames.
    from tasks.base.page import Page

    if _profile(gray):
        return 'owner_profile', (LOBBY_IDENTITY, PROFILE_CHAT, PROFILE_CARD, PROFILE_IDENTITY, PROFILE_SIGNATURE)
    if _matches(gray, _LOGIN):
        return 'login', (LOGIN_ACCOUNT,)
    if _matches(gray, GUILD_HONOURS_TITLE):
        return 'guild_notice', (GUILD_HEADER, GUILD_HONOURS)
    if _matches(gray, GUILD_CHAMPION_TITLE):
        return 'guild_notice', (GUILD_CHAMPION,)

    # The disconnect prompt can also appear over a private page. Its own
    # marker only identifies a stand-alone frame when both margins are black.
    _, top, _, bottom = DISCONNECT_DIALOG.area
    if not gray[:top].any() and not gray[bottom:].any() and _matches(gray, NETWORK_ERROR_DISCONNECT):
        return 'disconnect', ()

    def visible(name, fallback=None):
        # A mixed offline batch can contain server-gated pages absent from
        # this process's graph. Reuse their exact entry checks in that case.
        page = Page.all_pages.get('page_' + name)
        check = page.check_button if page is not None else fallback
        return check is not None and _matches(gray, check)

    if visible('knights_support') or _matches(gray, SUPPORT_TITLE):
        return 'members', _SUPPORT
    if visible('knights_shop', SHOP_CHECK):
        return 'guild_shop', _GUILD_BACKGROUND
    if visible('knights_weekly_task'):
        return 'guild_tasks', _GUILD_BACKGROUND
    if visible('knights_team_battle'):
        return 'guild_war', (GUILD_WAR_TEAMS,)
    if visible('menu') and _matches(gray, MAIN_GOTO_SANCTUARY):
        return 'lobby_menu', (LOBBY_IDENTITY,)
    if visible('main') or (_matches(gray, MAIN_GOTO_EPISODE) and _matches(gray, MAIN_GOTO_COMBAT)):
        return 'lobby', (LOBBY_IDENTITY,)
    if _matches(gray, BATTLE_START):
        # Only the fixed NPC reward label and medal justify exposing the
        # lower row. A moved or missing marker can put a player ID there.
        defender = ARENA_DEFENDER_NAME if _matches(gray, NPC_REWARD, fixed=True) else ARENA_DEFENDER
        return 'arena', (ARENA_ATTACKER, defender)
    if visible('arena') and _matches(gray, NPC_COMBAT_ENTRY):
        # The tab entry is also visible over player lists. Only the public
        # list's heading, not the entry or the selected row, proves NPCs.
        if _matches(gray, NPC_LIST_TITLE):
            return 'arena_npc', ()
        return 'arena_roster', (ARENA_ROSTER,)
    reconnect = _matches(gray, NETWORK_ERROR_ABNORMAL)
    # The same reconnect band can cover either the shop or an exploration
    # event. Only apply shop masks when both corner controls still identify it.
    if reconnect and _matches(gray, REFRESH) and _matches(gray, BUY_BOTTOM):
        return 'secret_shop_reconnect', (SHOP_CHAT, SHOP_ACCOUNT)
    if _matches(gray, EPISODE_BATTLE_CONTROLS_CHECK):
        return 'battle', ()
    if visible('artena_forge', ARTENA_CHECK):
        return 'artena_forge', ()
    if visible('sanctuary_heart') or _matches(gray, PURIFY):
        return 'sanctuary_heart', ()
    if visible('sanctuary_forest') or _matches(gray, (PENGUIN_SHOP_CHECK, PENGUIN_PURCHASE_CHECK, PENGUIN_REWARD_CHECK)):
        return 'sanctuary_forest', ()
    if _matches(gray, (EQUIPMENT_REROLL_CHECK, EQUIPMENT_REROLL_REPLACE_CHECK)):
        return 'equipment_reroll', ()
    if visible('dimensional_exploration_title', exploration.TITLE_CHECK):
        return 'dimensional_exploration_title', ()
    if visible('dimensional_exploration_lobby', exploration.LOBBY_CHECK):
        return 'dimensional_exploration_lobby', ()
    # These are task-local pages, not global navigation destinations. Pair
    # the small event marker with an exploration currency, not generic text.
    if _matches(gray, exploration.EVENT_CHECK) and _matches(gray, (exploration.FRAGMENT_ICON, exploration.CORE_ICON)):
        return ('exploration_event_reconnect' if reconnect else 'exploration_event'), ()
    if _matches(gray, exploration.MAP_CHECK) and _matches(gray, exploration.ROSTER_CHECK):
        return 'exploration_map', ()
    if _matches(gray, (exploration.CHAPTER_CHECK, exploration.HERO_PICKER_CHECK,
                       exploration.SETTLEMENT_CHECK, exploration.VICTORY_CHECK, exploration.FAILED_CHECK)):
        return 'dimensional_exploration', ()
    if (_matches(gray, (exploration.FRAGMENT_ICON, exploration.CORE_ICON))
            and _matches(gray, (exploration.SUPPLY_CHECK, exploration.PREPARE_CHECK, exploration.SACRIFICE_CHECK,
                                exploration.RECRUITMENT_CHECK, exploration.REWARD_LEAVE_CHECK))):
        return 'dimensional_exploration', ()
    # Unknown or unsupported scenes (including mail and guild rosters) stay local.
    for page in ('sanctuary', 'sanctuary_tower', 'secret_shop', 'store', 'combat_common',
                 'inventory_equipment', 'inventory', 'arena_hub'):
        if visible(page):
            return page, ()
    raise Withheld('unknown')


def redact(image: np.ndarray) -> Export:
    """Identify all layers on the original, then black out half-open rectangles on one copy."""
    if not isinstance(image, np.ndarray) or image.dtype != np.uint8 or image.ndim != 3:
        raise Withheld('format')
    height, width, channels = image.shape
    if channels != 3 or not 540 <= height <= 2160 or width * 9 != height * 16:
        raise Withheld('geometry')
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    if height != 720:
        gray = cv2.resize(gray, (1280, 720), interpolation=cv2.INTER_AREA)
    if gray.max() < 125 or any(not part.any() for part in np.split(gray, 2, axis=1)):
        raise Withheld('transition')
    try:
        scene, regions = _layers(gray)
        boxes = [(region.name.lower(), region.area) for region in regions]
        chat = _chat(gray, scene)
    except (cv2.error, OSError, RuntimeError, ScriptError) as exc:
        # Never substitute the raw frame when a template or detector fails.
        raise Withheld('analysis') from exc
    if chat:
        boxes.append(('chat', chat))
    if height != 720:
        # Round outwards so a stroke on the last row or column remains covered.
        boxes = [(name, (l * width // 1280, t * height // 720,
                         (r * width + 1279) // 1280, (b * height + 719) // 720))
                 for name, (l, t, r, b) in boxes]
    output = image.copy()
    for _, (left, top, right, bottom) in boxes:
        output[top:bottom, left:right] = 0
    return Export(output, scene, tuple(boxes))


def handle_sensitive_image(image):
    """Return the error-report copy; unsupported frames are not saved."""
    try:
        return redact(image).image
    except Withheld:
        return None


def handle_sensitive_logs(logs):
    return logs
