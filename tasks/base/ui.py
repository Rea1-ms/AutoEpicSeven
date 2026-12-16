import re
import cv2

import module.config.server as server_
from module.base.button import ButtonWrapper, ClickButton
from module.base.decorator import run_once
from module.base.timer import Timer
from module.base.utils import crop, extract_white_letters
from module.exception import GameNotRunningError, GamePageUnknownError, SessionInterrupted
from module.logger import logger
from module.ocr.language import resolve_ocr_lang
from module.ocr.ocr import Ocr, OcrWhiteLetterOnComplexBackground
from tasks.base.assets.assets_base_page import LOBBY_BACKGROUND, MENU_PETS_GIFT
from tasks.base.assets.assets_base_main_page import POPUP_OVERLAY, WHITE_STAR
from tasks.base.assets.assets_base_popup import (
    NEW_CHARACTER_VIDEO_PASS,
    NETWORK_ERROR_ABNORMAL,
    NETWORK_ERROR_DISCONNECT,
    TOUCH_TO_CLOSE,
)
from tasks.base.main_page import MainPage
from tasks.base.page import (
    KNIGHTS_CREST_SIMILARITY,
    Page,
    page_knights_team_battle,
    page_main,
    page_menu,
)
from tasks.base.popup import ANNOUNCEMENT_DONOT_REMIND
from tasks.dungeon.assets.assets_dungeon_episode_story import (
    EPISODE_STORY_SKIP,
    EPISODE_STORY_SKIP_CHECK,
    EPISODE_STORY_SKIP_CONFIRM,
)
from tasks.dungeon.assets.assets_dungeon_story_push_common import STORY_HISTORY_CHECK
from tasks.base.route_entry import match_route_entry
from tasks.base.resource_bar import ResourceBarMixin
from tasks.knights.assets.assets_knights_gvg import KNIGHTS_CREST, KNIGHTS_NOT_ENOUGH_PEOPLE
from tasks.knights.assets.assets_knights_activity_entries import ACTIVITY_PANEL_CHECK
from tasks.login.assets.assets_login import (
    LOGGED_OUT,
    LOGIN_AGE_RATING,
    LOGIN_AGREEMENT_UNCHECKED,
    LOGIN_ANNOUNCEMENT_CLOSE,
    LOGIN_CONFIRM,
    LOGIN_ERROR,
    LOGIN_LOADING,
    OCR_LOGIN_START,
    PATCH_APPLY,
    PATCH_PERCENT_SIGN,
    VERIFYING,
)
from tasks.login.assets.assets_login_maintenance import ANNOUNCEMENT_CLOSE
from tasks.login.assets.assets_login_popup import (
    CHECK_IN_CONFIRM,
    LOGIN_NETWORK_ERROR_10001,
    LOGIN_NETWORK_ERROR_CONFIRM,
    NEW_CHARACTER_CONFIRM,
)

class UI(ResourceBarMixin, MainPage):
    ui_current: Page
    ui_main_confirm_timer = Timer(0.2, count=0)
    UI_SWITCH_RETRY_SECONDS = 2
    UI_ENTRY_MATCH_TIMEOUT_SECONDS = 8

    def _ui_dynamic_origin_store(self) -> dict[str, Page]:
        if not hasattr(self, "_ui_dynamic_origins"):
            self._ui_dynamic_origins = {}
        return self._ui_dynamic_origins

    def _ui_get_dynamic_origin(self, page: Page) -> Page | None:
        if page.dynamic_return_button is None:
            return None
        return self._ui_dynamic_origin_store().get(page.dynamic_return_group)

    def _ui_set_dynamic_origin(self, page: Page, origin: Page) -> None:
        """
        Remember which page opened an overlay-like page.

        This state is intentionally narrow:
        - menu
        - popup families that share one close button

        We do not try to infer arbitrary "previous pages" for all routes.
        Only real overlay states that visually sit on top of another page get a
        runtime origin, so ui_goto() stays explainable and debuggable.
        """
        if page.dynamic_return_button is None:
            return
        if page.dynamic_return_group == origin.dynamic_return_group:
            return

        origins = self._ui_dynamic_origin_store()
        previous = origins.get(page.dynamic_return_group)
        if previous != origin:
            logger.info(f'UI dynamic origin: {page.dynamic_return_group} <- {origin}')
        origins[page.dynamic_return_group] = origin

    def _ui_clear_dynamic_origin(self, page: Page) -> None:
        if page.dynamic_return_button is None:
            return

        origins = self._ui_dynamic_origin_store()
        if page.dynamic_return_group in origins:
            logger.info(f'UI dynamic origin cleared: {page.dynamic_return_group}')
            origins.pop(page.dynamic_return_group, None)

    def _ui_build_dynamic_links(self) -> dict[Page, dict[Page, ButtonWrapper]]:
        """
        Build runtime-only edges used by Page.init_connection().

        These links are not part of the global static graph because their
        destination depends on what the route actually clicked earlier in the
        same session.
        """
        dynamic_links: dict[Page, dict[Page, ButtonWrapper]] = {}

        for page in Page.iter_pages():
            origin = self._ui_get_dynamic_origin(page)
            if origin is None or page.dynamic_return_button is None:
                continue
            dynamic_links.setdefault(page, {})[origin] = page.dynamic_return_button

        return dynamic_links

    def _ui_get_link_button(self, page: Page, destination: Page):
        button = page.links.get(destination)
        if button is not None:
            return button

        origin = self._ui_get_dynamic_origin(page)
        if origin == destination and page.dynamic_return_button is not None:
            return page.dynamic_return_button

        raise KeyError(f'No route button defined from {page} to {destination}')

    def _ui_record_transition(self, source: Page, button, target: Page) -> None:
        """
        Record overlay origins only for true "enter overlay" transitions.

        If the current page is leaving via its own dynamic_return_button, that
        click is a close action instead of a new overlay entry and must not
        overwrite the target's origin.
        """
        if source.dynamic_return_button is not None and button == source.dynamic_return_button:
            self._ui_clear_dynamic_origin(source)
            return

        if (
            source.dynamic_return_button is not None
            and target.dynamic_return_button is None
            and source.dynamic_return_group != target.dynamic_return_group
        ):
            self._ui_clear_dynamic_origin(source)

        self._ui_set_dynamic_origin(target, source)

    def _ui_match_route_entry(self, page: Page, button: ButtonWrapper):
        prefer_lower = None
        if page == page_main:
            # ui_page_confirm() can take newer screenshots. Recheck the usable
            # main page before reading its rank or matching an entry on that frame.
            if not self.is_in_main():
                return None
            level = self.read_main_account_level()
            if level is not None:
                prefer_lower = level.milestone_unlocked
        return match_route_entry(button, self.device.image, prefer_lower=prefer_lower)

    def _is_login_network_error_10001(self) -> bool:
        # The native dialog has a separate appearance from in-game network
        # popups. Match the code itself tightly so adjacent codes do not restart.
        return (
            server_.lang == 'global_cn'
            and self.appear(LOGIN_NETWORK_ERROR_10001, similarity=0.96)
            and self.appear(LOGIN_NETWORK_ERROR_CONFIRM)
        )

    def _is_login_startup_state(self) -> bool:
        if self._is_login_network_error_10001():
            return True

        # The CN first-launch agreement needs its own action before entering.
        if server_.is_cn_server(self.config.Emulator_PackageName) and self.appear(
            LOGIN_AGREEMENT_UNCHECKED, interval=0
        ):
            return True

        return self.is_in_login_confirm(interval=0) \
            or self.appear(LOGIN_LOADING, interval=0, similarity=0.75) \
            or self.appear(VERIFYING, interval=0) \
            or self.appear(PATCH_APPLY, interval=0) \
            or self.appear(PATCH_PERCENT_SIGN, interval=0)

    def _handle_login_handoff(self) -> bool:
        if self._owns_login_flow:
            return False

        if not self._is_login_startup_state():
            return False

        logger.warning('Login startup state appeared')
        raise SessionInterrupted('login startup state')

    def handle_ui_recovery(self) -> bool:
        """
        Retry transient errors in place. Losing the session unwinds the task.
        """
        # Let Login keep its own network-error loop so popup counting and
        # maintenance fallback remain effective there.
        if not self._owns_login_flow:
            # A missed retry still covers the page during the button cooldown.
            # Keep the interval chosen by the task that sent the click.
            if not self.get_interval_timer(NETWORK_ERROR_ABNORMAL).reached() and self.appear(NETWORK_ERROR_ABNORMAL):
                return True
            if self.handle_network_error():
                return True

        if self._handle_login_handoff():
            return True

        if self._handle_lobby_ui_hidden():
            return True

        return False

    def handle_story_dialogue(self, interval=1) -> bool:
        """Skip a story scene that appears outside the story tool.

        The scene toolbar has a history icon and a "Skip" button. Skipping asks
        for confirmation; the generic "Confirm" button is only clicked while
        the skip question itself is on screen.
        """
        if self.appear(EPISODE_STORY_SKIP_CHECK):
            return self.appear_then_click(EPISODE_STORY_SKIP_CONFIRM, interval=interval)
        if self.match_template_color(STORY_HISTORY_CHECK, threshold=25):
            return self.appear_then_click(EPISODE_STORY_SKIP, interval=interval)
        return False

    def _handle_lobby_ui_hidden(self, interval=5) -> bool:
        """The game hides its whole interface after about a minute without input.

        The lobby background is still visible but no page matches, so every
        task would stall until the stuck guard restarts the game. One tap on
        the empty middle of the lobby brings the interface back.
        """
        if not self.appear(LOBBY_BACKGROUND, similarity=0.9):
            return False
        if self.is_in_main():
            return False
        if not self.interval_is_reached(LOBBY_BACKGROUND, interval=interval):
            return False
        logger.info('Lobby interface is hidden, tap to show it')
        self.device.click(ClickButton((620, 340, 660, 380), name='LOBBY_SHOW_UI'))
        self.interval_reset(LOBBY_BACKGROUND, interval=interval)
        return True

    def _ui_process_appear(self, button, interval=0):
        if isinstance(button, ButtonWrapper):
            return self.appear(button, interval=interval)
        if callable(button):
            return button()
        if isinstance(button, (list, tuple)):
            for b in button:
                if self._ui_process_appear(b, interval=interval):
                    return True
            return False
        return self.appear(button, interval=interval)

    def ui_page_appear(self, page, interval=0):
        """
        Args:
            page (Page):
            interval:
        """
        if page == page_main:
            return self.is_in_main(interval=interval)
        if page == page_knights_team_battle:
            # Only the animated crest needs the task's lower threshold.
            # Keep the insufficient-members marker at its normal threshold.
            return self.appear(
                KNIGHTS_CREST, interval=interval, similarity=KNIGHTS_CREST_SIMILARITY
            ) or self.appear(KNIGHTS_NOT_ENOUGH_PEOPLE, interval=interval)
        return self._ui_process_appear(page.check_button, interval=interval)

    def ui_get_current_page(self, skip_first_screenshot=True, *, recover=None):
        """
        Args:
            skip_first_screenshot:
            recover: Optional callback that can leave a task-specific screen
                before the current screenshot is scanned for shared pages.

        Returns:
            Page:

        Raises:
            GameNotRunningError:
            GamePageUnknownError:
        """
        logger.info("UI get current page")

        @run_once
        def app_check():
            if not self.device.app_is_running():
                raise GameNotRunningError("Game not running")

        @run_once
        def minicap_check():
            if self.config.Emulator_ControlMethod == "uiautomator2":
                self.device.uninstall_minicap()

        @run_once
        def rotation_check():
            self.device.get_orientation()

        @run_once
        def cloud_login():
            if self.config.is_cloud_game:
                from tasks.login.login import Login
                login = Login(config=self.config, device=self.device)
                self.device.dump_hierarchy()
                login.cloud_try_enter_game()

        timeout = Timer(10, count=20).start()
        while 1:
            if skip_first_screenshot:
                skip_first_screenshot = False
                if not hasattr(self.device, "image") or self.device.image is None:
                    self.device.screenshot()
            else:
                self.device.screenshot()

            # A modal can leave a normal page marker visible behind it.
            if self.handle_ui_recovery():
                timeout.reset()
                continue
            if timeout.reached():
                break

            if recover is not None:
                recover()

            # Known pages
            for page in Page.iter_pages():
                if page.check_button is None:
                    continue
                if self.ui_page_appear(page=page):
                    logger.attr("UI", page.name)
                    self.ui_current = page
                    return page

            # Unknown page but able to handle
            logger.info("Unknown ui page")
            if self.ui_additional():
                timeout.reset()
                continue
            if self.handle_popup_cancel():
                timeout.reset()
                continue
            if self.handle_popup_confirm():
                timeout.reset()
                continue

            app_check()
            minicap_check()
            rotation_check()
            cloud_login()

        # Unknown page, need manual switching
        logger.warning("Unknown ui page")
        logger.attr("EMULATOR__SCREENSHOT_METHOD", self.config.Emulator_ScreenshotMethod)
        logger.attr("EMULATOR__CONTROL_METHOD", self.config.Emulator_ControlMethod)
        logger.attr("Lang", self.config.LANG)
        logger.warning("Starting from current page is not supported")
        logger.warning(f"Supported page: {[str(page) for page in Page.iter_pages()]}")
        logger.warning('Supported page: Any page with a "HOME" button on the upper-right')
        logger.critical("Please switch to a supported page before starting AES")
        raise GamePageUnknownError

    def ui_goto(self, destination, skip_first_screenshot=True, *, recover=None):
        """
        Args:
            destination (Page):
            skip_first_screenshot:
            recover: Optional callback returning True after leaving a
                task-specific screen on a freshly identified shared page.
        """
        # Create connection
        Page.init_connection(destination, extra_links=self._ui_build_dynamic_links())
        self.interval_clear(list(Page.iter_check_buttons()))

        logger.hr(f"UI goto {destination}")
        pending_source = None
        pending_target = None
        switch_retry = Timer(self.UI_SWITCH_RETRY_SECONDS, count=0)
        entry_wait_route = None
        entry_wait = Timer(self.UI_ENTRY_MATCH_TIMEOUT_SECONDS, count=4)
        while 1:
            if skip_first_screenshot:
                skip_first_screenshot = False
                if not hasattr(self.device, "image") or self.device.image is None:
                    self.device.screenshot()
            else:
                self.device.screenshot()

            if self.handle_ui_recovery():
                continue

            if recover is not None:
                try:
                    recovered = recover()
                except Exception:
                    Page.clear_connection()
                    raise
                if recovered:
                    # The callback has already confirmed the new page. A
                    # pending transition from before the handoff is now stale.
                    pending_source = pending_target = None
                    entry_wait_route = None

            # Destination page
            if self.ui_page_appear(destination):
                logger.info(f'Page arrive: {destination}')
                if self.ui_page_confirm(destination):
                    logger.info(f'Page arrive confirm {destination}')
                if destination == page_main:
                    self.sync_pending_resources()
                break

            if self.ui_additional():
                continue

            # Other pages
            clicked = False
            # Recognition must run on every frame, including during a retry
            # interval. Previously a five-second interval hid the source page
            # itself, letting overlapping inventory markers send BACK during
            # a transition. Prefer the expected next page, then the source;
            # only the repeated click (or an unrelated recovery route) waits.
            pages = list(dict.fromkeys(
                [pending_target, pending_source, *Page.iter_pages()]
            ))
            for page in pages:
                if page is None:
                    continue
                if page.parent is None or page.check_button is None:
                    continue
                if self.ui_page_appear(page):
                    if pending_source is not None and page != pending_target and not switch_retry.reached():
                        break
                    # Keep ui_goto deterministic: do not mix opportunistic side actions
                    # (e.g. MENU_PETS_GIFT) into route switching, otherwise navigation
                    # can be interrupted by transient popups/animations.
                    # self.handle_lang_check(page)
                    if self.ui_page_confirm(page):
                        logger.info(f'Page arrive confirm {page}')
                    button = self._ui_get_link_button(page, page.parent)
                    click_button = button
                    if page.parent in page.links_need_match:
                        click_button = self._ui_match_route_entry(page, button)
                        if click_button is None:
                            route = (page, page.parent)
                            if entry_wait_route != route:
                                entry_wait_route = route
                                entry_wait.reset()
                                logger.info(f'Waiting for UI route entry: {page} -> {page.parent}, {button}')
                            # Missing recognition must never fall through to a
                            # default/cached click or to another overlapping page.
                            # Repeated misses on this route do not reset its deadline.
                            if entry_wait.reached():
                                message = f'UI route entry not found: {page} -> {page.parent}, {button}'
                                logger.error(message)
                                Page.clear_connection()
                                raise GamePageUnknownError(message)
                            break
                    entry_wait_route = None
                    logger.info(f'Page switch: {page} -> {page.parent}')
                    self._ui_record_transition(page, button, page.parent)
                    self.device.click(click_button)
                    self.ui_button_interval_reset(button)
                    pending_source = page
                    pending_target = page.parent
                    switch_retry.reset()
                    clicked = True
                    break
            if clicked:
                continue

            # if self.handle_popup_single():
            #     continue
            if self.handle_popup_confirm():
                continue

        # Reset connection
        Page.clear_connection()

    def ui_ensure(self, destination, acquire_lang_checked=True, skip_first_screenshot=True, *, recover=None):
        """
        Args:
            destination (Page):
            acquire_lang_checked:
            skip_first_screenshot:
            recover: Optional task-specific recovery for scanning and routing.

        Returns:
            bool: If UI switched.
        """
        logger.hr("UI ensure")
        self.ui_get_current_page(skip_first_screenshot=skip_first_screenshot, recover=recover)

        self.ui_leave_special()

        if acquire_lang_checked:
            if self.acquire_lang_checked():
                self.ui_get_current_page(skip_first_screenshot=skip_first_screenshot, recover=recover)

        if self.ui_current == destination:
            logger.info("Already at %s" % destination)
            return False
        else:
            logger.info("Goto %s" % destination)
            self.ui_goto(destination, skip_first_screenshot=True, recover=recover)
            return True

    def ui_ensure_index(
            self,
            index,
            letter,
            next_button,
            prev_button,
            skip_first_screenshot=False,
            fast=True,
            interval=(0.2, 0.3),
    ):
        """
        Args:
            index (int):
            letter (Ocr, callable): OCR button.
            next_button (Button):
            prev_button (Button):
            skip_first_screenshot (bool):
            fast (bool): Default true. False when index is not continuous.
            interval (tuple, int, float): Seconds between two click.
        """
        logger.hr("UI ensure index")
        retry = Timer(1, count=2)
        while 1:
            if skip_first_screenshot:
                skip_first_screenshot = False
            else:
                self.device.screenshot()

            if isinstance(letter, Ocr):
                current = letter.ocr_single_line(self.device.image)
            else:
                current = letter(self.device.image)

            logger.attr("Index", current)
            diff = index - current
            if diff == 0:
                break
            if current == 0:
                logger.warning(f'ui_ensure_index got an empty current value: {current}')
                continue

            if retry.reached():
                button = next_button if diff > 0 else prev_button
                if fast:
                    self.device.multi_click(button, n=abs(diff), interval=interval)
                else:
                    self.device.click(button)
                retry.reset()

    def ui_click(
            self,
            click_button,
            check_button,
            appear_button=None,
            additional=None,
            retry_wait=5,
            skip_first_screenshot=True,
    ):
        """
        Args:
            click_button (ButtonWrapper):
            check_button (ButtonWrapper, callable, list[ButtonWrapper], tuple[ButtonWrapper]):
            appear_button (ButtonWrapper, callable, list[ButtonWrapper], tuple[ButtonWrapper]):
            additional (callable):
            retry_wait (int, float):
            skip_first_screenshot (bool):
        """
        if appear_button is None:
            appear_button = click_button
        logger.info(f'UI click: {appear_button} -> {check_button}')

        click_timer = Timer(retry_wait, count=retry_wait // 0.5)
        while 1:
            if skip_first_screenshot:
                skip_first_screenshot = False
            else:
                self.device.screenshot()

            # End
            if self._ui_process_appear(check_button):
                break

            # Click
            if click_timer.reached():
                if self._ui_process_appear(appear_button):
                    self.device.click(click_button)
                    click_timer.reset()
                    continue
            if additional is not None:
                if additional():
                    continue

    def is_in_main(self, interval=0):
        """
        判断是否在主界面且无弹窗遮盖

        双重判断：
        1. WHITE_STAR 模板匹配 → 确认在主页（只有主页有此元素）
        2. POPUP_OVERLAY 颜色匹配 → 确认无弹窗遮罩（MENU纯色区域，遮罩时变暗）

        Args:
            interval:

        Returns:
            bool:
        """
        self.device.stuck_record_add(WHITE_STAR)

        if interval and not self.interval_is_reached(WHITE_STAR, interval=interval):
            return False

        appear = False
        # 1. 模板匹配：主界面标志存在
        if WHITE_STAR.match_template_luma(self.device.image):
            # 2. 颜色检测：MENU 区域颜色正常（无遮罩）
            if POPUP_OVERLAY.match_color(self.device.image, threshold=30):
                appear = True

        if appear and interval:
            self.interval_reset(WHITE_STAR, interval=interval)

        return appear

    def _match_login_start_text(self):
        # The prompt can remain readable underneath a popup. Check the current
        # frame even while its close button is on cooldown.
        if any(self.appear(button, interval=0) for button in (
            ANNOUNCEMENT_CLOSE, NETWORK_ERROR_DISCONNECT, NETWORK_ERROR_ABNORMAL, TOUCH_TO_CLOSE,
        )):
            return False
        ocr = OcrWhiteLetterOnComplexBackground(OCR_LOGIN_START, lang=resolve_ocr_lang(self.config), name='LoginStart')
        text = ocr.ocr_single_line(self.device.image)
        # Chinese clients read the phrase directly; the English client says "Tap to Start".
        if not (
            text == '轻触画面开始'
            or re.sub(r'[^a-z]', '', text.lower()) == 'taptostart'
        ):
            return False
        # Text recognition provides no button offset. Click the original safe
        # title area, independent of any previous template search.
        LOGIN_CONFIRM.clear_offset()
        return True

    def is_in_login_confirm(self, interval=0, *, use_luma=True):
        """Observe readiness; only a nonzero interval reserves an enter retry.

        Recovery uses luma and Login uses RGB for legacy enter templates.
        Chinese title screens can also display an explicit enter prompt.
        """
        self.device.stuck_record_add(LOGIN_CONFIRM)

        if interval and not self.interval_is_reached(LOGIN_CONFIRM, interval=interval):
            return False

        if server_.is_oversea_server(self.config.Emulator_PackageName) and server_.lang == 'global_cn':
            # Require visible white strokes as well as the complete phrase.
            # Faded/blinking text waits for its bright frame; OCR confidence
            # alone does not distinguish dim popup backgrounds from readiness.
            if not self.image_color_count(OCR_LOGIN_START, color=(255, 255, 255), threshold=30, count=50):
                return False
            # Recovery visits this check on ordinary task frames too. A white
            # pixel count alone admits unrelated arena labels, causing OCR and
            # its logs on every frame. Compare only the bright glyphs against
            # the existing text asset so changing splash artwork is discarded.
            # This is a current-frame candidate filter, never a readiness cache
            # or polling interval: a newly visible title must proceed at once.
            # OCR still validates the full phrase, and popup checks below still
            # decide whether the background title is safe to interact with.
            observed = crop(self.device.image, OCR_LOGIN_START.area, copy=False)
            template = OCR_LOGIN_START.matched_button.image
            observed = cv2.inRange(extract_white_letters(observed, threshold=255), 0, 29)
            template = cv2.inRange(extract_white_letters(template, threshold=255), 0, 29)
            similarity = cv2.minMaxLoc(cv2.matchTemplate(observed, template, cv2.TM_CCOEFF_NORMED))[1]
            if similarity <= 0.85:
                return False
            appear = self._match_login_start_text()
        else:
            matcher = self.match_template_luma if use_luma else self.appear
            appear = matcher(LOGIN_CONFIRM, interval=0)
            if not appear and server_.is_cn_server(self.config.Emulator_PackageName):
                # Returning CN players can reach a title without the agreement
                # checkbox. Its fixed age badge gates OCR on ordinary task
                # frames, while the full prompt distinguishes it from loading.
                if not self.match_template_color(LOGIN_AGE_RATING):
                    return False
                if any(self.appear(button, interval=0) for button in (
                    LOGIN_AGREEMENT_UNCHECKED, LOGIN_ANNOUNCEMENT_CLOSE, LOGGED_OUT, LOGIN_ERROR,
                )):
                    return False
                appear = self._match_login_start_text()

        if appear and interval:
            self.interval_reset(LOGIN_CONFIRM, interval=interval)

        return appear

    def ui_goto_main(self, *, recover=None):
        return self.ui_ensure(destination=page_main, recover=recover)

    def ui_additional(self) -> bool:
        """
        Handle all possible popups during UI switching.
        处理 UI 切换过程中所有可能的弹窗

        E7 入场顺序：
        1. 签到奖励（确认）
        2. 新英雄入池（可选择跳过 - 确认）
        3. Buff 广告
        4. 捆绑礼包（轻触关闭）

        Returns:
            If handled any popup.
        """
        if self.handle_ui_recovery():
            return True

        # The guild activity panel uses the same bottom close artwork as ads.
        # A usable panel belongs to the page graph: generic popup handlers must
        # not close it before ui_goto can follow a sibling-tab edge. Check color
        # as well as the title, so a dimmed panel behind a real modal does not
        # suppress that modal's normal recovery handlers.
        if server_.lang in ('global_cn', 'global_en') and ACTIVITY_PANEL_CHECK.match_template_color(
            self.device.image, threshold=25
        ):
            return False

        # === E7 登录弹窗处理 ===

        # 0. 新通知/情报 - 一日内不再提示
        if self.appear_then_click(ANNOUNCEMENT_DONOT_REMIND, interval=2):
            logger.info('Closed announcement today')
            return True

        # 1. 签到奖励 - 点击确认
        if self.appear_then_click(CHECK_IN_CONFIRM, interval=2):
            logger.info('Closed check-in reward popup')
            return True

        # 2. 新英雄入池 - 先尝试跳过视频，再点击确认
        if self.appear_then_click(NEW_CHARACTER_VIDEO_PASS, interval=2):
            logger.info('Skipped new character video')
            return True
        if self.appear_then_click(NEW_CHARACTER_CONFIRM, interval=2):
            logger.info('Closed new character popup')
            return True

        # 3. 关闭广播的通知，防止影响识别
        if self.handle_broadcast(interval=1):
            logger.info('Handled broadcast popup')
            return True

        # 4. 跳过教学
        if self.handle_skip_tutorial(interval=1):
            logger.info('Skipped tutorial popup')
            return True

        # 4b. Story dialogue (any task may land on one): skip and confirm.
        if self.handle_story_dialogue(interval=1):
            logger.info('Skipped story dialogue')
            return True

        # 5. Buff 广告 - 点击关闭
        if self.handle_ad_buff_x_close(interval=2):
            logger.info('Closed buff ad popup')
            return True

        # 6. 各种捆绑礼包/公告 - 轻触关闭
        if self.handle_touch_to_close():
            logger.info('Closed popup via touch to close')
            return True

        # 7. 国服启动公告：高频出现，允许作为全局兜底弹窗处理
        if server_.is_cn_server(self.config.Emulator_PackageName) and self.appear_then_click(
            LOGIN_ANNOUNCEMENT_CLOSE, interval=2
        ):
            logger.info('Closed CN startup announcement from ui_additional')
            return True

        # === 通用弹窗处理 ===
        # if self.handle_popup_single():
        #     return True
        # if self.handle_popup_confirm():
        #     return True

        return False

    def handle_menu_pets_gift(self) -> bool:
        """
        Collect pets gift from menu if available.
        NOTE:
            Should be called explicitly by task logic, not inside ui_goto route switching.
        """
        if self.appear(MENU_PETS_GIFT, interval=0.5):
            from tasks.base.resource_scheduling import ResourceCoordinator

            ResourceCoordinator(self.config).request("PetsGift")
            self.device.click(MENU_PETS_GIFT)
            logger.info('Collected pets gift from menu')
            return True
        return False

    def _ui_button_confirm(
            self,
            button,
            confirm=Timer(0.1, count=0),
            timeout=Timer(2, count=6),
            skip_first_screenshot=True
    ):
        confirm.reset()
        timeout.reset()
        while 1:
            if skip_first_screenshot:
                skip_first_screenshot = False
            else:
                self.device.screenshot()

            # A fresh screenshot can lose the session during page confirmation.
            if self.handle_ui_recovery():
                confirm.reset()
                timeout.reset()
                continue
            if timeout.reached():
                logger.warning(f'_ui_button_confirm({button}) timeout')
                break

            if self.appear(button):
                if confirm.reached():
                    break
            else:
                confirm.reset()

    def ui_page_confirm(self, page):
        """
        Args:
            page (Page):

        Returns:
            bool: If handled
        """
        if page == page_main:
            self._ui_button_confirm(page.check_button)
            return True

        return False

    def ui_button_interval_reset(self, button):
        """
        Reset interval of some button to avoid mistaken clicks

        Args:
            button (Button):
        """
        pass

    def ui_leave_special(self):
        """
        E7: 暂无特殊界面需要离开，预留接口
        """
        return False
