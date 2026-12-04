import traceback

from pywebio.platform import page

import module.config.server as server_
from module.base.button import ButtonWrapper
from tasks.base.assets.assets_base_page import *
from tasks.base.assets.assets_base_popup import AD_BUFF_X_CLOSE
from tasks.base.assets.assets_base_main_page import MENU, MENU_CLOSE, WHITE_STAR
from tasks.mission_reward.assets.assets_mission_reward_entries import (
    MISSION_REWARD_CHECK,
    MISSION_REWARD_DAILY_ENTRY,
    MISSION_REWARD_DAILY_ENTRY_CHECK,
)
from tasks.secret_shop.assets.assets_secret_shop import SECRET_SHOP_CHECK
from tasks.reputation.assets.assets_reputation import REPUTATION_CHECK
from tasks.store.assets.assets_store_entries import STORE_CHECK
from tasks.arena.assets.assets_arena import (
    ARENA_CHECK,
    ARENA_COMMON_ENTRY,
    ARENA_HUB_CHECK,
    BATTLE_PASS_CHECK,
    BATTLE_PASS_ENTRY,
    SETTLING_INFO_ICON,
)
from tasks.dungeon.assets.assets_dungeon_configs_combat_entry import (
    ALTER_CHECK,
    COMMON_ENTRY,
    CONBAT_ENTRIES,
    HUNT_CHECK,
    SEASON_ENTRY,
    SEASON_CHECK,
    SPIRIT_ALTAR,
    URGENT_ENTRY,
    URGENT_TASKS,
    URGENT_CHECK,
)
from tasks.dungeon.assets.assets_dungeon_repeat_common import REPEAT_COMBAT_MENU
from tasks.dungeon.assets.assets_dungeon_configs_episode_entry import (
    EPISODE_CHOOSE,
)
from tasks.dungeon.assets.assets_dungeon_configs_side_story_entry import (
    EPISODE_PREVIEW_CHECK,
    MAP_CHECK,
    SIDE_STORY_CHECK,
    SIDE_STORY_GOTO_SPECIAL_BOOK_OF_TIME,
    SPECIAL_BOOK_OF_TIME_CHECK,
)
from tasks.knights.assets.assets_knights_main_page import (
    KNIGHTS_ACTIVITY_ENTRY,
    KNIGHTS_CHECK,
    TEAM_BATTLE_OPENING,
    WORLD_BOSS_CHECK,
    WORLD_BOSS_OPENING,
)
from tasks.knights.assets.assets_knights_gvg import (
    KNIGHTS_CREST,
    KNIGHTS_NOT_ENOUGH_PEOPLE,
)
from tasks.knights.assets.assets_knights_activity_support_entry import (
    SUPPORT_CHECK,
)
from tasks.knights.assets.assets_knights_activity_weekly_task_entry import (
    WEEKLY_TASK_CHECK,
    WEEKLY_TASK_ENTRY,
)
from tasks.mail.assets.assets_mail import SORTING_CRITERIA
from tasks.item.assets.assets_item_inventory import (
    EQUIPMENT_CHECK,
    EQUIPMENT_ENTRY,
    INVENTORY_CHECK,
)
from tasks.sanctuary.assets.assets_sanctuary import (
    ALCHEMISTS_TOWER,
    ALCHEMISTS_TOWER_CHECK,
    HEART_OF_EULERBIS,
    HEART_OF_EULERBIS_CHECK,
    FOREST_OF_ELVES,
)
from tasks.sanctuary.assets.assets_sanctuary_forest_of_elves import (
    ALTAR_OF_GROWTH,
)
from tasks.activity.assets.assets_activity_common import COMMON_ACTIVITY_CHECK
from tasks.activity.assets.assets_activity_special_26_6_25 import (
    MAIN_GOTO_SPECIAL_ACTIVITY,
    SPECIAL_ACTIVITY_FREE_GACHA_CHECK,
    ENERGY_DRINK_OBTAIN,
    SPECIAL_ACTIVITY_GOTO_TASK,
    SPECIAL_ACTIVITY_TASK_CHECK,
    SPECIAL_ACTIVITY_TASK_GOTO_SPECIAL_ACTIVITY_GACHA,
    SPECIAL_ACTIVITY_GOTO_SPECIAL_ACTIVITY_ENERGY

)
from tasks.login.assets.assets_login_popup import (
    ACTIVITY_2026SUMMER,
)


# The task and navigation must agree on this animated crest. Real guild-war
# frames can score around 0.80; using the default 0.85 only while navigating
# strands the task immediately after it has successfully read the counter.
KNIGHTS_CREST_SIMILARITY = 0.7


class Page:
    # Key: str, page name like "page_main"
    # Value: Page, page instance
    all_pages = {}

    @classmethod
    def clear_connection(cls):
        for page in cls.all_pages.values():
            page.parent = None

    @classmethod
    def iter_linked_pages(cls, page, extra_links=None):
        # Runtime overlay exits should win over same-depth static fallbacks.
        # Example: menu opened from a sanctuary sub-page should prefer
        # MENU_CLOSE -> that sub-page instead of MENU_GOTO_MAIN when both
        # routes are otherwise equally short.
        yielded = set()
        if extra_links is not None:
            for destination in extra_links.get(page, {}):
                yielded.add(destination)
                yield destination

        # Some E7 destinations are reachable from both page_main and page_menu
        # with the same hop count.
        # In those ties, keep the route local and use
        # the shared toolbar/menu hub instead of backing out to main first.
        for destination in page.link_priority:
            if destination not in page.links or destination in yielded:
                continue
            yielded.add(destination)
            yield destination

        for destination in page.links:
            if destination in yielded:
                continue
            yield destination

    @classmethod
    def init_connection(cls, destination, extra_links=None):
        """
        Initialize shortest-path parents on the page graph.

        This graph is unweighted, so a reverse breadth-first search already
        gives the same minimum-hop route we want. The old comment called this
        "A*", but there has never been any heuristic or edge-cost handling in
        the implementation.

        `extra_links` is reserved for runtime-only overlay exits, such as:
        - menu close -> the page that opened the menu
        - popup close -> the page that opened the popup

        Keep these links out of the static graph:
        1. they only exist after a real click has opened the overlay
        2. their destination depends on the current session context
        3. most routes should still be explainable by the static page graph

        Args:
            destination (Page):
            extra_links (dict[Page, dict[Page, ButtonWrapper]] | None):
        """
        cls.clear_connection()

        visited = [destination]
        visited = set(visited)
        while 1:
            new = visited.copy()
            for page in cls.iter_pages():
                if page in visited:
                    continue

                for linked_page in cls.iter_linked_pages(page, extra_links=extra_links):
                    if linked_page not in visited:
                        continue
                    page.parent = linked_page
                    new.add(page)
                    break
            if len(new) == len(visited):
                break
            visited = new

    @classmethod
    def iter_pages(cls):
        return cls.all_pages.values()

    @classmethod
    def iter_check_buttons(cls):
        for page in cls.all_pages.values():
            yield page.check_button

    def __init__(self, check_button, dynamic_return_button=None, dynamic_return_group=None):
        self.check_button = check_button
        self.links = {}
        self.links_need_match = set()
        self.link_priority = []
        self.shared_toolbar = False
        self.background_repeat_check = False
        self.dynamic_return_button = dynamic_return_button
        (filename, line_number, function_name, text) = traceback.extract_stack()[-2]
        self.name = text[:text.find('=')].strip()
        self.dynamic_return_group = dynamic_return_group or self.name
        self.parent = None
        Page.all_pages[self.name] = self

    def __eq__(self, other):
        if not isinstance(other, Page):
            return False
        return self.name == other.name

    def __hash__(self):
        return hash(self.name)

    def __str__(self):
        return self.name

    def link(self, button, destination, *, match_before_click=False):
        self.links[destination] = button
        # Matching is an edge policy, not a property inferred from asset count.
        # Fixed-coordinate routes and runtime overlay exits retain their behavior.
        if match_before_click:
            self.links_need_match.add(destination)
        else:
            self.links_need_match.discard(destination)

    def prefer_link(self, *destinations):
        for destination in destinations:
            if destination in self.link_priority:
                self.link_priority.remove(destination)
            self.link_priority.append(destination)


def link_shared_toolbar(*pages):
    """
    Register the top-right toolbar shared by most level-1 / level-2 E7 pages.

    This is intentionally modeled as explicit graph edges instead of ad-hoc
    route hacks, because these buttons are part of the normal page structure:
    - inventory may restore either the inventory container or equipment tab
    - mail is a direct jump target
    - menu is an overlay that should be reachable from many hub pages

    The helper only wires pages where these controls are expected to be stable.
    Deep combat / popup states are excluded on purpose.

    Shared-toolbar pages usually have two equally short ways to reach another
    hub destination:
    - BACK -> page_main -> main entry
    - MENU -> page_menu -> menu entry

    When both paths have the same hop count, prefer menu. It keeps navigation
    local and avoids pointless backtracking through the main page.
    """
    for page in pages:
        page.shared_toolbar = True
        page.background_repeat_check = True

        if page not in (page_inventory, page_inventory_equipment):
            page.link(MAIN_GOTO_INVENTORY, destination=page_inventory)
            page.link(MAIN_GOTO_INVENTORY, destination=page_inventory_equipment)

        if page != page_mail:
            page.link(MAIN_GOTO_MAIL, destination=page_mail)

        if page != page_menu:
            page.link(MENU, destination=page_menu)
            page.prefer_link(page_menu, page_main)


# Main page (use a stable main-page marker)
page_main = Page(WHITE_STAR)

# Menu (overlay/phone menu)
#
# MENU_CLOSE returns to the page that opened the menu, not a fixed page.
# The static graph keeps MENU_GOTO_MAIN as the stable fallback, while UI code
# injects a runtime-only close -> previous-page edge when that context exists.
page_menu = Page(
    MENU_CLOSE,
    dynamic_return_button=MENU_CLOSE,
    dynamic_return_group='overlay_menu',
)
page_menu.link(MENU_GOTO_MAIN, destination=page_main)
page_main.link(MENU, destination=page_menu)

# Gacha
page_gacha = Page(GACHA_CHECK)
page_gacha.link(BACK, destination=page_main)
page_main.link(MAIN_GOTO_GACHA, destination=page_gacha)

# Sanctuary
page_sanctuary = Page(SANCTUARY_CHECK)
page_sanctuary.link(BACK, destination=page_main)
page_main.link(MAIN_GOTO_SANCTUARY, destination=page_sanctuary)

# Sanctuary sub pages
page_sanctuary_forest = Page(ALTAR_OF_GROWTH)
page_sanctuary_forest.link(BACK, destination=page_sanctuary)
page_sanctuary.link(FOREST_OF_ELVES, destination=page_sanctuary_forest)

page_sanctuary_tower = Page(ALCHEMISTS_TOWER_CHECK)
page_sanctuary_tower.link(BACK, destination=page_sanctuary)
page_sanctuary.link(ALCHEMISTS_TOWER, destination=page_sanctuary_tower)

page_sanctuary_heart = Page(HEART_OF_EULERBIS_CHECK)
page_sanctuary_heart.link(BACK, destination=page_sanctuary)
page_sanctuary.link(HEART_OF_EULERBIS, destination=page_sanctuary_heart)

# Secret shop
page_secret_shop = Page(SECRET_SHOP_CHECK)
page_secret_shop.link(BACK, destination=page_main)
page_main.link(MAIN_GOTO_SECRET_SHOP, destination=page_secret_shop, match_before_click=True)

# This timed shop is only verified on the overseas Chinese client. Keep its
# page out of other clients' global page scans and require the live home entry
# before clicking: the entry disappears when the campaign is closed.
if server_.lang == "global_cn":
    from tasks.base.assets.assets_base_page import BACK
    from tasks.activity.assets.assets_activity_huche_shop import (
        HUCHE_SHOP_CHECK,
        MAIN_GOTO_HUCHE_SHOP,
    )

    page_huche_shop = Page(HUCHE_SHOP_CHECK)
    page_huche_shop.link(BACK, destination=page_main)
    page_main.link(MAIN_GOTO_HUCHE_SHOP, destination=page_huche_shop, match_before_click=True)

# Alencia handbook
if server_.is_oversea_server() and server_.lang == 'global_cn':
    from tasks.activity.assets.assets_activity_alencia_handbook import (
        ALENCIA_HANDBOOK_CHECK,
        ALENCIA_HANDBOOK_ENTRY,
        ALENCIA_HUB_CHECK,
        ALENCIA_REWARDS_CHECK,
        ALENCIA_REWARDS_ENTRY,
        MAIN_GOTO_ALENCIA_HUB,
    )

    page_alencia_hub = Page(ALENCIA_HUB_CHECK)
    page_alencia_hub.link(BACK, destination=page_main)
    page_main.link(MAIN_GOTO_ALENCIA_HUB, destination=page_alencia_hub, match_before_click=True)
    page_alencia_handbook = Page(ALENCIA_HANDBOOK_CHECK)
    page_alencia_handbook.link(BACK, destination=page_alencia_hub)
    page_alencia_hub.link(ALENCIA_HANDBOOK_ENTRY, destination=page_alencia_handbook, match_before_click=True)
    page_alencia_rewards = Page(ALENCIA_REWARDS_CHECK)
    page_alencia_rewards.link(BACK, destination=page_alencia_handbook)
    page_alencia_handbook.link(ALENCIA_REWARDS_ENTRY, destination=page_alencia_rewards, match_before_click=True)

# Mail
# Mail is another toolbar overlay page. BACK should normally return to the
# page that opened it, not always page_main. Keep page_main as static fallback
# for manual starts where no runtime origin is known yet.
page_mail = Page(
    SORTING_CRITERIA,
    dynamic_return_button=BACK,
    dynamic_return_group='overlay_mail',
)
page_mail.link(BACK, destination=page_main)
page_main.link(MAIN_GOTO_MAIL, destination=page_mail)

# Inventory container page: entering inventory may restore either the default tab
# or the equipment tab depending on the last opened state.
#
# Inventory behaves like a toolbar overlay as well:
# - entering it from another page should preserve that page as the return
#   destination for BACK
# - switching between inventory tabs must not overwrite that return origin
#
# Therefore the container page and equipment tab share the same dynamic return
# group so internal tab jumps stay inside one overlay family.
page_inventory = Page(
    (INVENTORY_CHECK, EQUIPMENT_CHECK),
    dynamic_return_button=BACK,
    dynamic_return_group='overlay_inventory',
)
page_inventory.link(BACK, destination=page_main)
page_main.link(MAIN_GOTO_INVENTORY, destination=page_inventory)

page_inventory_equipment = Page(
    EQUIPMENT_CHECK,
    dynamic_return_button=BACK,
    dynamic_return_group='overlay_inventory',
)
page_inventory_equipment.link(BACK, destination=page_main)
page_main.link(MAIN_GOTO_INVENTORY, destination=page_inventory_equipment)
page_inventory.link(EQUIPMENT_ENTRY, destination=page_inventory_equipment)

# Store
# Store sub-categories and their top tabs deliberately stay out of the global
# page graph. STORE_CHECK persists across those child views, while their outer
# selection markers overlap with concrete tab markers. The Store task handles
# that nested hierarchy with a local state loop after reaching this container.

page_store = Page(STORE_CHECK)
page_store.link(BACK, destination=page_main)
page_main.link(MAIN_GOTO_STORE, destination=page_store)

# Mission reward popup
#
# Since the 2026-04-02 international server update, weekly missions have been
# removed.  The popup now has two top-level tabs: daily missions and
# "Inheritance Journey" (继承之旅).  If the Inheritance Journey tab has
# unclaimed rewards, the popup defaults to that tab instead of daily missions.
# page_mission_reward is the popup container (any tab), page_mission_reward_daily
# is the daily missions tab specifically.  Both share the same overlay group so
# tab switching does not overwrite the dynamic return origin.
page_mission_reward = Page(
    MISSION_REWARD_CHECK,
    dynamic_return_button=AD_BUFF_X_CLOSE,
    dynamic_return_group='overlay_mission_reward',
)
page_mission_reward.link(AD_BUFF_X_CLOSE, destination=page_menu)

page_mission_reward_daily = Page(
    MISSION_REWARD_DAILY_ENTRY_CHECK,
    dynamic_return_button=AD_BUFF_X_CLOSE,
    dynamic_return_group='overlay_mission_reward',
)
page_mission_reward_daily.link(AD_BUFF_X_CLOSE, destination=page_menu)

page_mission_reward.link(MISSION_REWARD_DAILY_ENTRY, destination=page_mission_reward_daily)
page_menu.link(MENU_GOTO_MISSION_REWARD, destination=page_mission_reward)
page_menu.link(MENU_GOTO_MISSION_REWARD, destination=page_mission_reward_daily)

# Arena
page_arena = Page(ARENA_CHECK)
page_arena_settling = Page(SETTLING_INFO_ICON)
page_arena_hub = Page(ARENA_HUB_CHECK)
page_arena_hub.link(BACK, destination=page_main)
page_main.link(MAIN_ARENA_ENTRY, destination=page_arena_hub)
page_menu.link(MENU_ARENA_ENTRY, destination=page_arena_hub)
page_arena.link(BACK, destination=page_arena_hub)
page_arena_settling.link(BACK, destination=page_arena_hub)
page_arena_hub.link(ARENA_COMMON_ENTRY, destination=page_arena)

page_arena_battle_pass = Page(BATTLE_PASS_CHECK)
page_arena_battle_pass.link(BACK, destination=page_arena)
page_arena.link(BATTLE_PASS_ENTRY, destination=page_arena_battle_pass)

# Combat
# The common-page check must find the altar after event cards move it.
# Dungeon entry matching configures its own search ranges independently.
SPIRIT_ALTAR.load_search(CONBAT_ENTRIES.area)

# Combat season tab
page_combat_season = Page(SEASON_CHECK)
page_combat_season.link(BACK, destination=page_main)

# Combat common tab
page_combat_common = Page(SPIRIT_ALTAR)
page_combat_common.link(BACK, destination=page_main)

# Combat urgent tab
page_combat_urgent = Page(URGENT_TASKS)
page_combat_urgent.link(BACK, destination=page_main)

# Combat container page: entering combat may restore either season or common tab.
page_combat = Page((SEASON_CHECK, SPIRIT_ALTAR, URGENT_TASKS))
page_combat.link(BACK, destination=page_main)
page_main.link(MAIN_GOTO_COMBAT, destination=page_combat)
page_main.link(MAIN_GOTO_COMBAT, destination=page_combat_season)
page_main.link(MAIN_GOTO_COMBAT, destination=page_combat_common)
page_main.link(MAIN_GOTO_COMBAT, destination=page_combat_urgent)
page_combat_season.link(COMMON_ENTRY, destination=page_combat_common)
page_combat_common.link(SEASON_ENTRY, destination=page_combat_season)
page_combat_urgent.link(COMMON_ENTRY, destination=page_combat_common)
page_combat_urgent.link(SEASON_ENTRY, destination=page_combat_season)

# Automaton Tower (monthly tower, CN and overseas Chinese clients). The landing page,
# floor list and team preparation page have different identities; keeping them
# separate prevents a delayed floor transition from being read as a new entry.
if server_.lang in ("cn", "global_cn"):
    from tasks.automaton_tower.assets.assets_automaton_tower import (
        AUTOMATON_TOWER_CHOOSE_TEAM,
        AUTOMATON_TOWER_ENTER,
        AUTOMATON_TOWER_ENTRY,
        AUTOMATON_TOWER_LANDING_CHECK,
        AUTOMATON_TOWER_PREPARE_CHECK,
    )

    page_automaton_tower = Page(AUTOMATON_TOWER_LANDING_CHECK)
    page_automaton_tower.link(BACK, destination=page_combat_season)
    page_combat_season.link(
        AUTOMATON_TOWER_ENTRY,
        destination=page_automaton_tower,
        match_before_click=True,
    )

    page_automaton_tower_floor = Page(AUTOMATON_TOWER_CHOOSE_TEAM)
    page_automaton_tower_floor.link(BACK, destination=page_automaton_tower)
    page_automaton_tower.link(AUTOMATON_TOWER_ENTER, destination=page_automaton_tower_floor)

    page_automaton_tower_prepare = Page(AUTOMATON_TOWER_PREPARE_CHECK)
    page_automaton_tower_prepare.link(BACK, destination=page_automaton_tower_floor)
    page_automaton_tower_floor.link(
        AUTOMATON_TOWER_CHOOSE_TEAM,
        destination=page_automaton_tower_prepare,
    )
else:
    # Keep the task module importable for unsupported servers.  No page is
    # registered in ``Page.all_pages`` on those clients.
    page_automaton_tower = None
    page_automaton_tower_floor = None
    page_automaton_tower_prepare = None
page_menu.link(MENU_GOTO_COMBAT, destination=page_combat)
page_menu.link(MENU_GOTO_COMBAT, destination=page_combat_season)
page_menu.link(MENU_GOTO_COMBAT, destination=page_combat_common)
page_menu.link(MENU_GOTO_COMBAT, destination=page_combat_urgent)

if server_.lang == "global_cn":
    page_combat_season.link(URGENT_ENTRY, destination=page_combat_urgent)
    page_combat_common.link(URGENT_ENTRY, destination=page_combat_urgent)
    page_urgent_tasks = Page(URGENT_CHECK)
    page_urgent_tasks.link(BACK, destination=page_combat_urgent)
    page_combat_urgent.link(URGENT_TASKS, destination=page_urgent_tasks)

# Dimensional exploration (overseas clients)
if server_.lang in ("global_cn", "global_en"):
    from tasks.dimensional_exploration.assets.assets_dimensional_exploration import (
        LOBBY_CHECK, TITLE_CHECK, TITLE_ENTER, EXPLORATION_ENTRY,
    )

    # Match within the card-header strip so new activities can move this entry
    # horizontally. The matched button offset is also the click destination.
    page_dimensional_exploration_title = Page(TITLE_CHECK)
    page_dimensional_exploration_title.link(BACK, destination=page_combat_common)
    page_combat_common.link(EXPLORATION_ENTRY, destination=page_dimensional_exploration_title,
                            match_before_click=True)
    page_dimensional_exploration_lobby = Page(LOBBY_CHECK)
    page_dimensional_exploration_lobby.link(BACK, destination=page_dimensional_exploration_title)
    page_dimensional_exploration_title.link(TITLE_ENTER, destination=page_dimensional_exploration_lobby)

# Combat stage selection page (element / grade)
page_combat_stage = Page((ALTER_CHECK, HUNT_CHECK))
page_combat_stage.link(BACK, destination=page_combat_common)

# Combat prepare page
page_combat_prepare = Page(REPEAT_COMBAT_MENU)
page_combat_prepare.link(BACK, destination=page_combat_stage)

# Episode
page_episode = Page(EPISODE_CHOOSE)
page_episode.link(BACK, destination=page_main)
page_main.link(MAIN_GOTO_EPISODE, destination=page_episode)
page_menu.link(MENU_GOTO_EPISODE, destination=page_episode)

if server_.lang in ('cn', 'global_cn'):
    from tasks.dungeon.assets.assets_dungeon_episode_navigation import (
        EPISODE_SELECTOR_CHECK,
        EPISODE_SELECTOR_ENTRY,
    )

    # The blue map control opens this selector. BACK on the selector returns
    # to the current map; BACK on the map leaves adventure for the main page.
    # Keep those transitions separate so switching episodes cannot leave the
    # adventure flow, and match the entry before using its current position.
    page_episode_selector = Page(EPISODE_SELECTOR_CHECK)
    page_episode.link(EPISODE_SELECTOR_ENTRY, destination=page_episode_selector, match_before_click=True)
    page_episode_selector.link(BACK, destination=page_episode)

# Side Story
page_side_story = Page(SIDE_STORY_CHECK)
page_side_story.link(BACK, destination=page_main)
page_main.link(MAIN_GOTO_SIDE_STORY, destination=page_side_story)
page_menu.link(MENU_GOTO_SIDE_STORY, destination=page_side_story)

page_side_story_time_book = Page(SPECIAL_BOOK_OF_TIME_CHECK)
page_side_story_time_book.link(BACK, destination=page_side_story)
page_side_story.link(SIDE_STORY_GOTO_SPECIAL_BOOK_OF_TIME, destination=page_side_story_time_book)

page_side_story_episode_preview = Page(EPISODE_PREVIEW_CHECK)
page_side_story_episode_preview.link(BACK, destination=page_side_story_time_book)

page_side_story_map = Page(MAP_CHECK)
page_side_story_map.link(BACK, destination=page_side_story_episode_preview)

# Pets
page_pets = Page(PETS_CHECK)
page_pets.link(BACK, destination=page_main)
page_menu.link(MENU_GOTO_PETS, destination=page_pets)

# Reputation
page_reputation = Page(REPUTATION_CHECK)
page_reputation.link(BACK, destination=page_main)
page_menu.link(MENU_GOTO_REPUTATION, destination=page_reputation)

# Special Activity
page_common_activity = Page(COMMON_ACTIVITY_CHECK)
page_common_activity.link(BACK, destination=page_main)
page_main.link(MAIN_GOTO_COMMON_ACTIVITY, destination=page_common_activity, match_before_click=True)

# The task dialog has its own positive identity and a local close control.
# Register its return edge so a resumed daily check can restore the activity
# container before the batch chooses a sidebar tab. Other languages have no
# verified dialog assets and must not scan this page.
if server_.is_oversea_server() and server_.lang == 'global_cn':
    from tasks.activity.assets.assets_activity_epic_path import (
        EPIC_PATH_DAILY_TASK_CHECK,
        EPIC_PATH_TASK_CLOSE,
    )

    page_epic_path_daily = Page(EPIC_PATH_DAILY_TASK_CHECK)
    page_epic_path_daily.link(EPIC_PATH_TASK_CLOSE, destination=page_common_activity)

page_special_activity = Page(ACTIVITY_2026SUMMER)
page_special_activity.link(BACK, destination=page_main)
page_main.link(MAIN_GOTO_SPECIAL_ACTIVITY, destination=page_special_activity)

page_special_activity_task = Page(SPECIAL_ACTIVITY_TASK_CHECK)
page_special_activity_task.link(BACK, destination=page_main)
page_special_activity.link(SPECIAL_ACTIVITY_GOTO_TASK, destination=page_special_activity_task)

page_special_activity_gacha = Page(SPECIAL_ACTIVITY_FREE_GACHA_CHECK)
page_special_activity_gacha.link(BACK, destination=page_main)
page_special_activity_task.link(SPECIAL_ACTIVITY_TASK_GOTO_SPECIAL_ACTIVITY_GACHA, destination=page_special_activity_gacha)

page_special_activity_energy_drink = Page(ENERGY_DRINK_OBTAIN)
page_special_activity_energy_drink.link(BACK, destination=page_main)
page_special_activity_gacha.link(SPECIAL_ACTIVITY_GOTO_SPECIAL_ACTIVITY_ENERGY, destination=page_special_activity_energy_drink)
page_special_activity_task.link(SPECIAL_ACTIVITY_GOTO_SPECIAL_ACTIVITY_ENERGY, destination=page_special_activity_energy_drink)
page_special_activity.link(SPECIAL_ACTIVITY_GOTO_SPECIAL_ACTIVITY_ENERGY, destination=page_special_activity_energy_drink)

# Knights
page_knights = Page(KNIGHTS_CHECK)
page_knights.link(BACK, destination=page_main)
page_menu.link(MENU_GOTO_KNIGHTS, destination=page_knights)

page_knights_support = Page(SUPPORT_CHECK)
page_knights_support.link(AD_BUFF_X_CLOSE, destination=page_knights)
page_knights.link(KNIGHTS_ACTIVITY_ENTRY, destination=page_knights_support)

page_knights_weekly_task = Page(WEEKLY_TASK_CHECK)
page_knights_weekly_task.link(AD_BUFF_X_CLOSE, destination=page_knights)
page_knights_support.link(WEEKLY_TASK_ENTRY, destination=page_knights_weekly_task)

# Guild shop captures currently cover the overseas Chinese member-shop layout.
# Keep unsupported clients out of page scans rather than importing empty assets.
if server_.is_oversea_server() and server_.lang == 'global_cn':
    from tasks.knights.assets.assets_knights_shop_entries import SHOP_CHECK, SHOP_ENTRY
    from tasks.knights.assets.assets_knights_activity_entries import SUPPORT_TAB_ENTRY

    page_knights_shop = Page(SHOP_CHECK)
    page_knights_shop.link(AD_BUFF_X_CLOSE, destination=page_knights)
    page_knights_support.link(SHOP_ENTRY, destination=page_knights_shop, match_before_click=True)
    page_knights_weekly_task.link(SHOP_ENTRY, destination=page_knights_shop, match_before_click=True)
    page_knights_shop.link(WEEKLY_TASK_ENTRY, destination=page_knights_weekly_task)
    page_knights_shop.link(SUPPORT_TAB_ENTRY, destination=page_knights_support, match_before_click=True)
    page_knights_weekly_task.link(SUPPORT_TAB_ENTRY, destination=page_knights_support, match_before_click=True)

page_knights_world_boss = Page(WORLD_BOSS_CHECK)
page_knights_world_boss.link(BACK, destination=page_knights)
page_knights.link(WORLD_BOSS_OPENING, destination=page_knights_world_boss)

page_knights_team_battle = Page((KNIGHTS_CREST, KNIGHTS_NOT_ENOUGH_PEOPLE))
page_knights_team_battle.link(BACK, destination=page_knights)
page_knights.link(TEAM_BATTLE_OPENING, destination=page_knights_team_battle)

# Menu direct destinations that now have dedicated overlay assets.
page_menu.link(MENU_GOTO_GACHA, destination=page_gacha)
page_menu.link(MENU_GOTO_STORE, destination=page_store)

# Most stable hub pages share the same top-right toolbar.
shared_toolbar_pages = [
    page_main,
    page_gacha,
    page_sanctuary,
    page_sanctuary_forest,
    page_sanctuary_heart,
    page_secret_shop,
    page_store,
    page_arena,
    page_arena_settling,
    page_arena_hub,
    page_arena_battle_pass,
    page_combat_season,
    page_combat_common,
    page_combat_urgent,
    page_combat_stage,
    page_combat_prepare,
    page_episode,
    page_side_story,
    page_side_story_time_book,
    page_side_story_episode_preview,
    page_side_story_map,
    page_pets,
    page_reputation,
    page_knights,
    page_knights_world_boss,
    page_knights_team_battle,
]
if server_.lang == "global_cn":
    shared_toolbar_pages.append(page_urgent_tasks)
if server_.lang in ('cn', 'global_cn'):
    shared_toolbar_pages.append(page_episode_selector)

link_shared_toolbar(*shared_toolbar_pages)

# These pages share the same top-right controls for routing, but background
# repeat-combat precheck should not rely on them:
# - gacha never reaches a repeat-combat background state
# - combat prepare is already inside the local dungeon flow and does not show
#   the stable top-right repeat marker used by startup precheck
page_gacha.background_repeat_check = False
page_combat_prepare.background_repeat_check = False
