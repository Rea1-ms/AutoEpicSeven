if __name__ == "__main__":
    if not __package__:
        import sys
        from pathlib import Path as _Path

        sys.path[0] = str(_Path(__file__).resolve().parents[2])
    from dev_tools.testing.task_debug import run_step

    run_step("tasks.dungeon.dungeon", "Combat",
             "进入战斗选择页，不选关或开战。")
    raise SystemExit(0)

import module.config.server as server
from module.exception import RequestHumanTakeover
from module.logger import logger
from tasks.activity.scheduling import schedule_activity_after_battle
from tasks.base.page import (
    page_combat,
    page_episode,
    page_side_story,
)
from tasks.base.resource_bar import RESOURCE_BAR_LAYOUT_COMBAT
from tasks.base.resource_scheduling import ResourceCoordinator
from tasks.base.ui import UI
from tasks.dungeon.burnout import CombatBurnoutMixin
from tasks.dungeon.daily import DailyCombatMixin
from tasks.dungeon.episode import EpisodeNavigateMixin
from tasks.dungeon.entry import CombatEntryMixin
from tasks.dungeon.execute import CombatExecuteMixin
from tasks.dungeon.hunt import HuntNavigateMixin
from tasks.dungeon.plan import COMBAT_PLANS, HUNT_PLAN
from tasks.dungeon.prepare import CombatPrepare
from tasks.dungeon.repeat import (
    REPEAT_RESOURCE_SNAPSHOT_UNAVAILABLE,
    CombatRepeatMixin,
)
from tasks.dungeon.rune_balance import RuneBalanceMixin
from tasks.dungeon.runtime import CombatRuntimeMixin, is_background_repeat_combat_active
from tasks.dungeon.side_story import SideStoryNavigateMixin
from tasks.dungeon.urgent_tasks import UrgentTasksNavigateMixin
from tasks.mission_reward.scheduling import should_schedule_mission_reward
from tasks.item.rune_inventory import RuneInventoryMixin


class Combat(
    DailyCombatMixin,
    RuneBalanceMixin,
    RuneInventoryMixin,
    CombatRepeatMixin,
    CombatBurnoutMixin,
    CombatRuntimeMixin,
    CombatExecuteMixin,
    CombatEntryMixin,
    HuntNavigateMixin,
    EpisodeNavigateMixin,
    SideStoryNavigateMixin,
    UrgentTasksNavigateMixin,
    CombatPrepare,
    UI,
):
    COMBAT_RESOURCE_BAR_TIMEOUT_SECONDS = 1
    COMBAT_RESOURCE_BAR_TIMEOUT_COUNT = 2
    COMBAT_CHECK_SIMILARITY = 0.8
    COMBAT_STATE_COLOR_THRESHOLD = 30
    COMBAT_ENTRY_TIMEOUT_SECONDS = 25
    COMBAT_SELECT_TIMEOUT_SECONDS = 20
    COMBAT_PREPARE_TIMEOUT_SECONDS = 25
    COMBAT_RUN_TIMEOUT_SECONDS = 90
    COMBAT_WATCH_TIMEOUT_SECONDS = 20
    COMBAT_MISSING_CHECK_CONFIRM_SECONDS = 1
    COMBAT_EXIT_TIMEOUT_SECONDS = 25
    COMBAT_SCROLL_INTERVAL_SECONDS = 1
    COMBAT_SCROLL_SETTLE_SECONDS = 1.5
    COMBAT_ELEMENT_CLICK_PENDING_SECONDS = 1.2
    COMBAT_BACKGROUND_CHECK_MINUTES = 1
    COMBAT_GRADE_PENDING_SECONDS = 2.5
    COMBAT_START_PENDING_SECONDS = 4.5
    COMBAT_TOGGLE_INTERVAL_SECONDS = 1
    COMBAT_START_INTERVAL_SECONDS = 1.2
    COMBAT_RESULT_INTERVAL_SECONDS = 1
    COMBAT_MAX_SCROLLS = 6
    COMBAT_SCROLL_X = 1100
    COMBAT_SCROLL_START_Y = 620
    COMBAT_SCROLL_END_Y = 220

    @staticmethod
    def _should_schedule_mission_reward(
        completed_sessions: int, runtime_active: bool
    ) -> bool:
        """
        Review rewards after at least one combat session has fully settled.

        completed_sessions excludes merely starting a server repeat session:
        that session credits daily stamina only after its settlement. However,
        a fast batch can settle while runtime_active describes a separate
        background repeat. That active repeat must not suppress the fast
        batch's review, nor may requesting review settle the repeat itself.
        """
        return completed_sessions > 0

    def _configured_dungeon_domain(self) -> str:
        domain = getattr(self.config, "Combat_Domain", "Hunt")
        # Urgent Tasks used to be a regular domain option during initial
        # development.  Treat that persisted value as Hunt after the feature
        # moved into its own daily section, so an upgraded profile still has a
        # valid regular dungeon to resume after the urgent priority pass.
        return "Hunt" if domain == "UrgentTasks" else domain

    def _dungeon_domain(self) -> str:
        return (
            getattr(self, "_combat_domain_override", None)
            or self._configured_dungeon_domain()
        )

    def _combat_plan(self):
        return COMBAT_PLANS.get(self._dungeon_domain(), HUNT_PLAN)

    def _combat_is_farm_task(self) -> bool:
        return (
            getattr(getattr(self.config, "task", None), "command", "Combat")
            == "CombatFarm"
        )

    def _combat_element(self) -> str:
        if self._dungeon_domain() == "Hunt":
            return self._hunt_element()
        target = getattr(self, "_rune_balance_target", None)
        if self._rune_balance_enabled() and target is not None:
            return target.element
        return getattr(self.config, "Combat_Element", "Water")

    def _combat_grade(self) -> str:
        domain = self._dungeon_domain()
        if domain == "Episode4":
            return self._combat_episode_target().stage_label
        if domain == "Saint37":
            return "3-7"
        if domain == "UrgentTasks":
            return self._urgent_tasks_difficulty()
        if domain == "SpiritAltar":
            target = getattr(self, "_rune_balance_target", None)
            if self._rune_balance_enabled() and target is not None:
                return target.grade
            return getattr(self.config, "Combat_AltarGrade", "Hell")
        if domain == "Hunt" and self._hunt_boss() == "Ogre":
            return "Dimensional"
        return getattr(self.config, "Combat_HuntGrade", "Hell")

    def _combat_fast_enabled(self) -> bool:
        return bool(getattr(self.config, "Combat_FastCombat", True))

    def _combat_supports_fast_combat(self) -> bool:
        """
        Return whether the current combat target provides a fast-combat toggle.

        Saint 3-7 and Dimensional Hunt do not expose the fast-combat button on
        the prepare page. GUI-side hiding alone is not enough because an old
        persisted config may still keep FastCombat=True. Keep this rule on the
        backend so state loops do not try to click a missing toggle and get
        stuck on the prepare page.
        """
        domain = self._dungeon_domain()
        if domain == "Saint37":
            return False
        return not (domain == "Hunt" and self._combat_grade() == "Dimensional")

    def _combat_should_use_fast(self) -> bool:
        if not self._combat_supports_fast_combat():
            return False
        if not self._uses_server_repeat_combat() and is_background_repeat_combat_active(
            self.config
        ):
            logger.info("Combat: background repeat combat active, use normal combat")
            return False
        return self._combat_fast_enabled()

    def _combat_delay_after_settled(self) -> None:
        budget = getattr(self, "_daily_combat_budget", None)
        if budget is not None and budget.active:
            self._daily_combat_delay(budget)
            return
        if self._combat_is_farm_task():
            self.config.task_delay(minute=self.COMBAT_BACKGROUND_CHECK_MINUTES)
            return
        # Burnout mode schedules the next run by stamina regeneration. It
        # only applies to fully settled runs; failure paths keep the normal
        # failure retry interval.
        if self._combat_burnout_schedule():
            return
        self.config.task_delay(server_update=True)

    def _combat_should_call_mission_reward(self) -> bool:
        return not self._combat_is_farm_task()

    def _combat_should_cleanup_saint37_reward_items(self) -> bool:
        if self._uses_server_repeat_combat():
            return False
        return self._combat_is_saint37() and bool(
            getattr(self.config, "Combat_Saint37AutoRecycle", False)
        )

    def _update_standard_prepare_resource_snapshot(self, skip_first_screenshot=True):
        """Read the normal prepare-page resource bar without opening repeat.

        A locked server-repeat button is a valid game state. The top resource
        bar remains available on the prepare page, so fast combat can use the
        same stamina budget and finish this run while repeat setup is skipped.
        """
        return self.ocr_resource_bar_status(
            layout=RESOURCE_BAR_LAYOUT_COMBAT,
            layout_name="CombatPrepare",
            skip_first_screenshot=skip_first_screenshot,
            timeout_seconds=self.COMBAT_RESOURCE_BAR_TIMEOUT_SECONDS,
            timeout_count=self.COMBAT_RESOURCE_BAR_TIMEOUT_COUNT,
        )

    def _is_in_dungeon_context(self) -> bool:
        """
        Return whether the current screen is already inside the dungeon flow.

        When this is true we do not normalize to main before continuing,
        because doing so would destroy useful local context such as:
        - an already opened prepare page
        - a stage selection page that the user intentionally left open
        - a side-story sub-page on the Saint 3-7 route
        """
        return (
            self._is_prepare_page()
            or self._is_stage_page()
            or self._is_combat_general_board()
            or self._is_combat_season_board()
            or self._is_combat_urgent_board()
            or self._is_side_story_page()
            or self._is_time_book_page()
            or self._is_episode_preview_page()
            or self._is_side_story_map_page()
            or self._is_supporter_page()
            or self._is_urgent_tasks_detail_page()
            or self._is_episode_stage_page()
            or self._is_episode_choose_page()
            or self._is_episode_supporter_page()
        )

    def _is_in_saint37_flow_context(self) -> bool:
        """
        Return whether the current screen is already on the Saint 3-7 route.

        Saint 3-7 lives under Side Story instead of the normal combat hub.
        Generic combat boards such as `page_combat_common` are still "dungeon
        context", but they are not useful local context for the Saint flow and
        should be routed into `page_side_story` before navigation starts.
        """
        return (
            self._is_prepare_page()
            or self._is_side_story_page()
            or self._is_time_book_page()
            or self._is_episode_preview_page()
            or self._is_side_story_map_page()
            or self._is_supporter_page()
        )

    def _is_in_episode4_flow_context(self) -> bool:
        return (
            self._is_prepare_page()
            or self._is_episode_selector()
            or self._is_episode_choose_page()
            or self._is_episode_stage_page()
            or self._is_episode_supporter_page()
        )

    def _is_background_repeat_check_page(self, page) -> bool:
        return bool(getattr(page, "background_repeat_check", False))

    def _tower_exit_recovery(self):
        from tasks.automaton_tower.entry import AutomatonTowerEntry

        return AutomatonTowerEntry(self.config, device=self.device).leave_tower

    def _prepare_background_repeat_check_context(self) -> None:
        """
        Normalize to a safe page before checking for an old background run.

        Why this exists:
            Old repeat-combat session handling has higher priority than opening
            a new dungeon flow. Before deciding whether to continue the current
            local flow or route into a fresh one, we must first answer:

                "Is there already an older background repeat-combat session
                that this task should adopt instead of starting a new run?"

            That question can only be asked on a safe page:
            - a shared-toolbar page where the top-right repeat marker is
              expected to be stable
            - or page_main as the global fallback

            Do not detect directly on arbitrary current screenshots. A local
            dungeon page may still be valid context for the *new* flow while
            being unsafe for old-session detection, and those two concerns must
            stay separate.

        Current policy:
            - If the current page is already a safe background-repeat precheck
              page, keep that local context and run the old-session detection
              there.
            - Otherwise, normalize to main first, then perform the old-session
              detection on main.

        We keep this separate from the real combat flow on purpose. The
        old-session branch must be decided before we continue any new Combat
        or Saint37 navigation.
        """
        if self._combat_runtime_active():
            return

        # A running detail window is a valid adoption context even though it
        # covers the toolbar page. Read/close it in the repeat watcher before
        # generic navigation has a chance to dismiss or misclassify it.
        if self._uses_server_repeat_combat() and self._is_repeat_result_window():
            return

        # The inventory's BACK can restore a tower screen after this scan.
        # Keep the same opt-in recovery through the entire route to main.
        recover = self._tower_exit_recovery()
        current = self.ui_get_current_page(skip_first_screenshot=True, recover=recover)
        if self._is_supporter_page():
            # The side-story choose-team page is already deep inside the local
            # dungeon flow. It does not expose the stable top-right background
            # repeat marker used by startup precheck, so do not try to treat it
            # like a shared-toolbar page. Normalize to main first, then run the
            # old-session adoption check there.
            logger.info(
                "Combat: goto main before checking background repeat combat from supporter page"
            )
            self.ui_goto_main(recover=recover)
            self.device.screenshot()
            return

        if self._is_background_repeat_check_page(current):
            logger.info(f"Combat: precheck background repeat combat on {current}")
            self.device.screenshot()
            return

        logger.info(
            "Combat: current page is unsafe for background repeat precheck, goto main"
        )
        self.ui_goto_main(recover=recover)
        self.device.screenshot()

    def _dungeon_navigate(self, skip_first_screenshot=True) -> bool:
        domain = self._dungeon_domain()
        if domain == "Episode4":
            return self._navigate_episode4(skip_first_screenshot=skip_first_screenshot)
        if domain == "Saint37":
            return self._navigate_side_story(
                skip_first_screenshot=skip_first_screenshot
            )
        if domain == "UrgentTasks":
            return self._navigate_urgent_tasks(
                skip_first_screenshot=skip_first_screenshot
            )

        plan = self._combat_plan()
        success = self._enter_stage_page(
            plan, skip_first_screenshot=skip_first_screenshot
        )
        if success:
            success = self._select_element(
                plan, skip_first_screenshot=skip_first_screenshot
            )
        if success:
            success = self._enter_prepare_page(
                plan, skip_first_screenshot=skip_first_screenshot
            )
        return success

    def run(self, *, resume_only=False) -> bool:
        logger.hr("Combat", level=1)
        if resume_only and not self._combat_runtime_active():
            logger.warning("Combat: no active session left to settle")
            return False
        completed_sessions = 0
        normal_session_settled = False
        settled_session = None

        if self._rune_balance_enabled() and server.lang != "global_cn":
            logger.warning("Rune balance currently supports global-server Chinese only")
            self.config.task_delay(server_update=True)
            return True

        if (
            server.is_oversea_server(self.config.Emulator_PackageName)
            and server.lang != "global_cn"
        ):
            logger.info(
                "Combat: the new global-server repeat flow currently supports Chinese assets only; "
                f"skip language={server.lang}"
            )
            self.config.task_delay(server_update=True)
            return True

        if not self.device.app_is_running():
            from tasks.login.login import Login

            Login(self.config, device=self.device).app_start()

        self._daily_combat_budget = self._new_daily_combat_budget()
        if not self._combat_is_farm_task():
            ResourceCoordinator(self.config).begin("Combat")
        ResourceCoordinator(self.config).invalidate("stamina")

        if not hasattr(self.device, "image") or self.device.image is None:
            self.device.screenshot()

        # Before opening a new dungeon flow, first make sure we are on a page
        # where the background repeat marker is expected to be visible, then
        # adopt the old session if one is still alive.
        self._prepare_background_repeat_check_context()
        self._adopt_existing_background_repeat_combat()

        if self._combat_runtime_active():
            session = self._combat_runtime_session()
            logger.info("Combat: background session active, watch current session")
            if session.get("source"):
                logger.attr("CombatSessionSource", session.get("source"))
            if session.get("state"):
                logger.attr("CombatSessionState", session.get("state"))
            logger.attr("CombatSessionDomain", session.get("domain"))
            logger.attr("CombatSessionElement", session.get("element"))
            logger.attr("CombatSessionGrade", session.get("grade"))

            if (
                session.get("state") != "result"
                and not self._is_repeat_result_window()
                and not self.is_in_main(interval=0)
            ):
                # Return to main so the session can keep running in background.
                self.ui_goto_main(recover=self._tower_exit_recovery())

            status = self._watch_repeat_combat(skip_first_screenshot=True)
            if status == "finished":
                completed_sessions += 1
                settled_session = session
                self._settle_daily_repeat_budget(session)
                self._combat_runtime_clear()
                if session.get("domain") == "UrgentTasks":
                    normal_session_settled = not bool(
                        session.get("resume_normal", True)
                    )
                    logger.info(
                        "Combat UrgentTasks: repeat session settled, "
                        "continue daily attempts and reward exchange"
                    )
                else:
                    normal_session_settled = True
                    logger.info(
                        "Combat: regular repeat session settled, "
                        "check prioritized Urgent Tasks before scheduling"
                    )

            if status == "lost":
                self._combat_runtime_clear()
                if resume_only:
                    # A manual wait authorizes settlement, not a replacement
                    # run with a new stamina budget if the marker disappeared.
                    logger.warning("Combat: background session lost, cannot confirm settlement")
                    return False
                logger.warning("Combat: background session lost, relaunch combat")
            elif status != "finished":
                self._delay_running_repeat_combat()
                return True

        urgent_tasks_enabled = self._urgent_tasks_enabled()
        urgent_tasks_checked = (
            urgent_tasks_enabled
            and server.lang == "global_cn"
            and self._urgent_tasks_checked_today()
        )

        if (
            urgent_tasks_enabled
            and server.lang == "global_cn"
            and not urgent_tasks_checked
        ):
            self._combat_domain_override = "UrgentTasks"
            logger.info("Combat: check prioritized daily Urgent Tasks")

            if not self._is_in_urgent_tasks_flow_context():
                self.ui_goto(page_combat, skip_first_screenshot=True)

            urgent_success, urgent_completed = self._run_urgent_tasks_daily(
                skip_first_screenshot=True
            )
            completed_sessions += urgent_completed

            if urgent_success and getattr(self, "_urgent_tasks_repeat_started", False):
                session = self._combat_runtime_build()
                session["resume_normal"] = not normal_session_settled
                self._combat_runtime_set(session)
                self._delay_running_repeat_combat()
                return True

            self._combat_runtime_clear()
            if urgent_success:
                urgent_success = self._leave_to_main(skip_first_screenshot=True)

            self._combat_domain_override = None
            if not urgent_success:
                self._leave_to_main(skip_first_screenshot=True)
                self.config.task_delay(success=False)
                return False
        elif urgent_tasks_checked:
            logger.info("Combat: Urgent Tasks already checked this server day")
        elif urgent_tasks_enabled:
            logger.info(
                "Combat: prioritized Urgent Tasks currently support "
                f"global-server Chinese only, skip language={server.lang}"
            )

        if normal_session_settled:
            self._rune_balance_after_settled(settled_session)
            should_schedule_reward = (
                self._combat_should_call_mission_reward()
                and self._should_schedule_mission_reward(
                    completed_sessions,
                    runtime_active=self._combat_runtime_active(),
                )
            )
            if should_schedule_reward:
                if should_schedule_mission_reward(self.config):
                    self.config.task_call("MissionReward", force_call=False)
                schedule_activity_after_battle(self.config)
            self._combat_delay_after_settled()
            return True

        domain = self._dungeon_domain()

        self._prepare_rune_balance_target()

        if domain == "Episode4":
            # Invalid saved material/episode combinations must fail before
            # entering a map; never silently substitute a different material.
            self._combat_episode_target()
            if self._is_in_episode4_flow_context():
                logger.info("Combat Episode: continue local episode flow")
            else:
                logger.info("Combat Episode: route to episode hub before navigation")
                self.ui_goto(page_episode, skip_first_screenshot=True)
        elif domain == "Saint37":
            if self._is_in_saint37_flow_context():
                logger.info("Combat Saint37: continue local side story flow")
            else:
                logger.info("Combat Saint37: route to side story hub before navigation")
                self.ui_goto(page_side_story, skip_first_screenshot=True)
        elif not self._is_in_dungeon_context() and not self.is_in_main(interval=0):
            # Route into the combat hub only after the old-background-session
            # adoption check has already had a chance to run on main.
            self.ui_goto(page_combat, skip_first_screenshot=True)
        elif self._is_in_dungeon_context():
            logger.info("Combat: continue local dungeon flow")

        fast_combat_allowed = self._combat_fast_enabled()
        fast_combat_selected = self._combat_should_use_fast()
        fast_combat_prepared_count = 0
        fast_combat_completed_count = 0
        repeat_combat_planned = True
        repeat_combat_started = False
        server_repeat_requested = self._uses_server_repeat_combat()
        server_repeat_available = server_repeat_requested

        logger.attr("CombatDomain", domain)
        logger.attr("CombatElement", self._combat_element())
        if domain == "Hunt":
            logger.attr("CombatHuntBoss", self._hunt_boss())
        logger.attr("CombatGrade", self._combat_grade())
        logger.attr("CombatFastCombatSupported", self._combat_supports_fast_combat())
        logger.attr("CombatFastCombatAllowed", fast_combat_allowed)
        logger.attr("CombatFastCombatSelected", fast_combat_selected)
        logger.attr("CombatFastCombatCount", self._combat_fast_count())
        if self._uses_server_repeat_combat():
            logger.attr(
                "CombatRepeatCombatLeifCount",
                "stamina // 80"
                if self._combat_burnout_enabled() and self._repeat_leif_step() == 1
                else self._repeat_combat_leif_count(),
            )
            logger.attr(
                "CombatRepeatPrioritizeStamina", self._repeat_prioritize_stamina()
            )
            logger.attr("CombatRepeatGearMode", self._repeat_gear_mode())
        elif self._combat_burnout_enabled():
            logger.attr("CombatRepeatCombatCount", "maximum affordable")
        else:
            logger.attr("CombatRepeatCombatCount", self._combat_repeat_count())
        logger.attr("CombatRepeatCombatPlanned", repeat_combat_planned)
        if domain == "Saint37":
            logger.attr(
                "CombatSaint37AutoRecycle",
                self._combat_should_cleanup_saint37_reward_items(),
            )

        success = self._dungeon_navigate(skip_first_screenshot=True)

        prepare_resources = None
        current_stamina = None
        if success:
            if server_repeat_requested:
                prepare_resources = self._update_prepare_resource_snapshot(
                    skip_first_screenshot=True
                )
                if (
                    prepare_resources is not None
                    and prepare_resources.get(REPEAT_RESOURCE_SNAPSHOT_UNAVAILABLE)
                ):
                    # The game reports this stage as not yet eligible for
                    # server repeat. Keep the current run useful: read the
                    # ordinary top resource bar, use fast combat if enabled,
                    # and leave without opening repeat settings again.
                    server_repeat_available = False
                    repeat_combat_planned = False
                    prepare_resources = self._update_standard_prepare_resource_snapshot(
                        skip_first_screenshot=True
                    )
            else:
                prepare_resources = self._update_prepare_resource_snapshot(
                    skip_first_screenshot=True
                )
            success = prepare_resources is not None
            if prepare_resources is not None:
                stamina = prepare_resources.get("stamina")
                current_stamina = self._combat_available_stamina(stamina.value if stamina is not None else None)

        if (
            success
            and not server_repeat_available
            and fast_combat_selected
            and self._is_fast_combat_locked()
        ):
            logger.info("Combat: fast combat locked, check remaining combat modes")
            fast_combat_selected = False

        if success and not server_repeat_available:
            if fast_combat_selected:
                if current_stamina is None:
                    logger.warning("Combat: no stamina field available for fast combat")
                    success = False
                else:
                    fast_prepare, fast_combat_prepared_count = (
                        self._prepare_fast_combat(
                            stamina=current_stamina,
                            use_max=self._combat_is_farm_task(),
                            skip_first_screenshot=True,
                        )
                    )
                    if fast_prepare == "fallback":
                        fast_combat_selected = False
                    elif fast_prepare == "no_stamina":
                        logger.info("Combat: no stamina available, leave prepare page")
                        self._combat_runtime_clear()
                        if self._leave_to_main(skip_first_screenshot=True):
                            self._combat_delay_after_settled()
                            return True
                        self.config.task_delay(success=False)
                        return False
                    else:
                        success = fast_prepare == "ready"

        if (
            success
            and server_repeat_requested
            and not server_repeat_available
            and not fast_combat_selected
        ):
            # A locked repeat button only permits the fast-only branch when
            # fast combat is actually usable. Exhausted/disabled fast combat
            # must not silently mark an unperformed farming task as complete.
            message = (
                "Combat: server repeat is unavailable and fast combat cannot run. "
                "Check the pet and complete this stage in foreground before retrying."
            )
            logger.critical(message)
            raise RequestHumanTakeover(message)

        if success and server_repeat_available:
            if self._daily_combat_budget.active:
                leif = prepare_resources.get("leif")
                return self._run_daily_combat_batch(
                    self._daily_combat_budget, current_stamina or 0,
                    leif=leif.value if leif is not None else 0,
                )
            target_leif_count = self._server_repeat_target_leif_count(current_stamina)
            logger.attr("CombatRepeatTargetLeifCount", target_leif_count)
            fast_stamina = current_stamina or 0

            if target_leif_count > 0:
                success = self._prepare_repeat_combat(
                    leif_count=target_leif_count,
                    skip_first_screenshot=True,
                )
                if success:
                    success = self._run_repeat_combat(skip_first_screenshot=True)
                    repeat_combat_started = success

                if success:
                    prepared_leif_count = getattr(
                        self, "_repeat_combat_prepared_leif_count", target_leif_count
                    )
                    reserved_stamina, fast_stamina = self._server_repeat_stamina_budget(
                        current_stamina or 0,
                        prepared_leif_count,
                        self._repeat_prioritize_stamina(),
                    )
                    logger.attr("CombatRepeatReservedStamina", reserved_stamina)
                    logger.attr("CombatFastAvailableStamina", fast_stamina)
            else:
                logger.info("Combat: less than one 80-stamina unit, skip server repeat")

            if success and fast_combat_selected and fast_stamina > 0:
                fast_prepare, fast_combat_prepared_count = self._prepare_fast_combat(
                    stamina=fast_stamina,
                    use_max=False,
                    skip_first_screenshot=True,
                )
                if fast_prepare == "ready":
                    success = self._run_fast_combat(skip_first_screenshot=True)
                    if success:
                        fast_combat_completed_count = fast_combat_prepared_count
                        completed_sessions += 1
                elif fast_prepare == "fallback":
                    fast_combat_selected = False
                elif fast_prepare == "no_stamina":
                    logger.info("Combat: remaining stamina cannot start fast combat")
                else:
                    success = False

        elif success:
            if fast_combat_selected:
                success = self._run_fast_combat(skip_first_screenshot=True)
                if success:
                    fast_combat_completed_count = fast_combat_prepared_count
                    completed_sessions += 1
                    if not server_repeat_requested:
                        prepare_resources = self._update_prepare_resource_snapshot(
                            skip_first_screenshot=True
                        )
                        success = prepare_resources is not None
                        if prepare_resources is not None:
                            stamina = prepare_resources.get("stamina")
                            current_stamina = self._combat_available_stamina(stamina.value if stamina is not None else None)

            if success and repeat_combat_planned:
                if server_repeat_available:
                    success = self._prepare_repeat_combat(skip_first_screenshot=True)
                    if success:
                        success = self._run_repeat_combat(skip_first_screenshot=True)
                        repeat_combat_started = success
                else:
                    stamina_cost = self._combat_stage_stamina_cost()
                    affordable_count = None
                    if stamina_cost is not None:
                        assert current_stamina is not None
                        affordable_count = current_stamina // stamina_cost
                        logger.attr("CombatRepeatAffordableCount", affordable_count)

                    if not (
                        self._combat_is_farm_task() or self._combat_burnout_enabled()
                    ):
                        fixed_remaining = max(
                            self._combat_repeat_count() - fast_combat_completed_count,
                            0,
                        )
                        if affordable_count is None:
                            affordable_count = fixed_remaining
                        else:
                            affordable_count = min(affordable_count, fixed_remaining)
                        logger.attr("CombatRepeatFixedRemainingCount", fixed_remaining)

                    if affordable_count == 0:
                        if (
                            not (
                                self._combat_is_farm_task()
                                or self._combat_burnout_enabled()
                            )
                            and fast_combat_completed_count
                            >= self._combat_repeat_count()
                        ):
                            logger.info(
                                "Combat: fixed combat count completed by fast combat"
                            )
                        else:
                            logger.info(
                                "Combat: insufficient stamina for pet repeat combat"
                            )
                    else:
                        use_max_repeat = (
                            self._combat_is_farm_task()
                            or self._combat_burnout_enabled()
                        )
                        success = self._prepare_repeat_combat(
                            use_max=use_max_repeat,
                            affordable_count=affordable_count,
                            completed_count=fast_combat_completed_count,
                            skip_first_screenshot=True,
                        )
                        if success:
                            success = self._run_repeat_combat(
                                skip_first_screenshot=True
                            )
                            repeat_combat_started = success

        if completed_sessions:
            ResourceCoordinator(self.config).request("Combat", keys=("stamina",))
        if success and (not repeat_combat_started or server_repeat_requested):
            success = self._leave_to_main(skip_first_screenshot=True)

        logger.attr("CombatRepeatCombatStarted", repeat_combat_started)

        if success:
            should_schedule_reward = (
                self._combat_should_call_mission_reward()
                and self._should_schedule_mission_reward(
                    completed_sessions,
                    runtime_active=repeat_combat_started,
                )
            )
            if should_schedule_reward:
                if should_schedule_mission_reward(self.config):
                    self.config.task_call("MissionReward", force_call=False)
                schedule_activity_after_battle(self.config)
            if repeat_combat_started:
                self._combat_runtime_set(self._combat_runtime_build())
                self._delay_running_repeat_combat()
            else:
                self._combat_runtime_clear()
                if completed_sessions:
                    self._rune_balance_after_settled()
                self._combat_delay_after_settled()
            return True

        self._combat_runtime_clear()
        self._leave_to_main(skip_first_screenshot=True)
        should_schedule_reward = (
            self._combat_should_call_mission_reward()
            and self._should_schedule_mission_reward(
                completed_sessions,
                runtime_active=self._combat_runtime_active(),
            )
        )
        if should_schedule_reward:
            if should_schedule_mission_reward(self.config):
                self.config.task_call("MissionReward", force_call=False)
            schedule_activity_after_battle(self.config)
        self.config.task_delay(success=False)
        return False


def debug_step(config, device):
    task = Combat(config, device=device)
    task.ui_goto(page_combat, skip_first_screenshot=True)
