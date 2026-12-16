"""
Epic Seven 宠物商店模块

流程:
    menu -> MENU_GOTO_PETS -> PETS_CHECK
    ADOPTION_ENTRY -> ADOPTION_ONE_FREE
    轮询:
        - ADOPTION_RESULT: 截图保存 -> 关闭 AD_BUFF_X_CLOSE 两次 -> 回到 PETS_CHECK
        - PETS_PACK_FULL: 直接报错并请求人工处理
"""
if __name__ == "__main__":
    if not __package__:
        import sys
        from pathlib import Path as _Path

        sys.path[0] = str(_Path(__file__).resolve().parents[2])
    from dev_tools.testing.task_debug import run_step

    run_step("tasks.pets.pets", "Pets",
             "进入宠物之家，不领养。")
    raise SystemExit(0)

from datetime import datetime
from pathlib import Path
import re

import numpy as np
import module.config.server as server
from module.base.button import ClickButton
from module.base.timer import Timer
from module.base.utils import save_image
from module.exception import RequestHumanTakeover
from module.logger import logger
from module.ocr.ocr import DigitCounter, Ocr
from tasks.base.assets.assets_base_page import BACK
from tasks.base.page import page_pets
from tasks.base.ui import UI
from tasks.pets.assets.assets_pets import (
    ADOPTION_CHECK,
    ADOPTION_ENTRY,
    ADOPTION_FREE_UNAVAILABLE,
    ADOPTION_ONE_FREE,
    ADOPTION_RESULT,
    OCR_PACK_FULL,
    OCR_PETS_SELECTED,
    PETS_PACK_FULL,
    PETS_RELEASE_AUTO_SELECT,
    PETS_RELEASE_CHECK,
    PETS_RELEASE_CONFIRM,
    PETS_RELEASE_ENTRY,
    PETS_RELEASE_REWARD,
    PETS_RELEASE_SETTINGS,
)


def parse_selected_count(text: str) -> int | None:
    """Read ``Selected Pet(s): N`` from the Release screen."""
    matches = re.findall(r"\d+", text or "")
    return int(matches[-1]) if matches else None


def green_check_pixels(image, center: tuple[int, int]) -> int:
    """Count green-ish pixels in a checkbox; checked boxes use a green tick."""
    x, y = center
    crop = image[y - 10:y + 11, x - 10:x + 11]
    if crop.size == 0:
        return 0
    red = crop[..., 0].astype(np.int16)
    green = crop[..., 1].astype(np.int16)
    blue = crop[..., 2].astype(np.int16)
    return int(np.sum((green - blue > 20) & (green - red > 10)))


class Pets(UI):
    """
    宠物商店
    """

    RELEASE_GRADE_CHECKBOXES = (
        ("ReleaseGradeS", 534, 468, False),
        ("ReleaseGradeA", 621, 468, False),
        ("ReleaseGradeB", 708, 468, False),
        ("ReleaseGradeC", 797, 468, True),
        ("ReleaseGradeD", 883, 468, True),
    )
    RELEASE_SPECIAL_CHECKBOX = (534, 512)
    RELEASE_CHECKBOX_GREEN_THRESHOLD = 20
    RELEASE_AUTO_SELECT_APPLY = ClickButton(
        (620, 290, 680, 330), name="PETS_RELEASE_AUTO_SELECT_APPLY"
    )
    RELEASE_CONFIRM_BUTTON = ClickButton(
        (692, 625, 929, 691), name="PETS_RELEASE_CONFIRM_BUTTON"
    )

    def _save_result(self, tag="adoption"):
        now = datetime.now()
        day = now.strftime("%Y%m%d")
        ts = now.strftime("%Y%m%d_%H%M%S_%f")
        folder = Path("log/pets") / day
        folder.mkdir(parents=True, exist_ok=True)
        image_path = folder / f"{ts}_{tag}.png"
        save_image(self.device.image, str(image_path))

    def _precheck_pack_full_on_pets(self) -> bool | None:
        if not hasattr(self.device, "image") or self.device.image is None:
            self.device.screenshot()
        if not self.appear(page_pets.check_button):
            return None

        for _ in range(2):
            full = self._check_pack_full_by_ocr()
            if full is False:
                self._pack_full_checked = True
                return False
            self.device.screenshot()

        return None

    def _check_pack_full_by_ocr(self) -> bool | None:
        lang = self.config.Emulator_GameLanguage
        if lang == "auto" or not lang:
            lang = "cn"
        current, _, total = DigitCounter(
            OCR_PACK_FULL, lang=lang, name="OCR_PACK_FULL"
        ).ocr_single_line(self.device.image)
        if total <= 0:
            logger.debug("Pets pack OCR miss or invalid total")
            return None
        if current > total:
            logger.warning(f'Pets pack OCR invalid: {current}/{total}')
            return None
        if current >= total:
            logger.critical(
                f"Pets pack full: {current}/{total}. "
                "Please clear pet inventory before running Pets again."
            )
            raise RequestHumanTakeover
        return False

    def _read_pack_count(self) -> tuple[int, int] | None:
        lang = self.config.Emulator_GameLanguage
        if lang == "auto" or not lang:
            lang = "cn"
        current, _, total = DigitCounter(
            OCR_PACK_FULL, lang=lang, name="OCR_PACK_FULL"
        ).ocr_single_line(self.device.image)
        if total <= 0 or current > total:
            logger.warning(f"Pets pack count OCR invalid: {current}/{total}")
            return None
        return current, total

    def _precheck_pack_count_on_pets(self) -> tuple[int, int] | None:
        if not hasattr(self.device, "image") or self.device.image is None:
            self.device.screenshot()
        if not self.appear(page_pets.check_button):
            return None
        for _ in range(2):
            count = self._read_pack_count()
            if count is not None:
                return count
            self.device.screenshot()
        return None

    def _checked_green(self, center: tuple[int, int]) -> bool:
        return (
            green_check_pixels(self.device.image, center)
            >= self.RELEASE_CHECKBOX_GREEN_THRESHOLD
        )

    def _set_release_checkbox(self, center, desired: bool, key: str) -> bool:
        x, y = center
        click_button = ClickButton(
            (x - 18, y - 18, x + 18, y + 18),
            name=f"PETS_RELEASE_CHECK_{key}",
        )
        click_timer = Timer(0.9, count=0).start()
        timeout = Timer(7, count=35).start()
        while 1:
            self.device.screenshot()
            if not self.appear(PETS_RELEASE_SETTINGS):
                logger.warning("Pets: Auto Select settings closed unexpectedly")
                return False
            if self._checked_green(center) == desired:
                return True
            if click_timer.reached():
                self.device.click_record_remove(click_button)
                self.device.click(click_button)
                click_timer.reset()
            if timeout.reached():
                logger.warning(
                    f"Pets: could not set Auto Select checkbox {key} to {desired}"
                )
                return False

    def _open_release_screen(self) -> bool:
        timeout = Timer(12, count=48).start()
        while 1:
            self.device.screenshot()
            if self.handle_touch_to_close(interval=1):
                continue
            if self.handle_network_error():
                continue
            if self.match_template_color(PETS_RELEASE_CHECK):
                return True
            if self.appear_then_click(PETS_RELEASE_ENTRY, interval=1.2):
                continue
            if timeout.reached():
                logger.warning("Pets: Release screen did not open")
                return False

    def _open_auto_select_settings(self) -> bool:
        timeout = Timer(8, count=32).start()
        while 1:
            self.device.screenshot()
            if self.appear(PETS_RELEASE_SETTINGS):
                return True
            if self.handle_network_error():
                continue
            if self.appear_then_click(PETS_RELEASE_AUTO_SELECT, interval=1.0):
                continue
            if timeout.reached():
                logger.warning("Pets: Auto Select settings did not open")
                return False

    def _configure_auto_select(self) -> bool:
        self.device.screenshot()
        if not self.appear(PETS_RELEASE_SETTINGS):
            return False
        for key, x, y, default in self.RELEASE_GRADE_CHECKBOXES:
            desired = bool(getattr(self.config, f"Pets_{key}", default))
            if not self._set_release_checkbox((x, y), desired, key):
                return False
        include_special = bool(
            getattr(self.config, "Pets_IncludeSpecialPets", False)
        )
        # The game checkbox is inverted: "Do not include Special Pets".
        if not self._set_release_checkbox(
            self.RELEASE_SPECIAL_CHECKBOX,
            not include_special,
            "IncludeSpecialPets",
        ):
            return False

        # Closing the settings popup applies the filters and immediately
        # selects all matching level-1 pets.
        self.device.click_record_remove(self.RELEASE_AUTO_SELECT_APPLY)
        self.device.click(self.RELEASE_AUTO_SELECT_APPLY)
        timeout = Timer(8, count=32).start()
        while 1:
            self.device.screenshot()
            if not self.appear(PETS_RELEASE_SETTINGS):
                break
            if self.handle_network_error():
                continue
            if timeout.reached():
                logger.warning("Pets: Auto Select settings did not close")
                return False
        settle = Timer(1.0, count=4).start()
        while not settle.reached():
            self.device.screenshot()
        return True

    def _read_selected_count(self) -> int | None:
        timeout = Timer(5, count=20).start()
        while 1:
            self.device.screenshot()
            lang = self.config.Emulator_GameLanguage
            if lang == "auto" or not lang:
                lang = "cn"
            text = Ocr(
                OCR_PETS_SELECTED, lang=lang, name="PetsSelected"
            ).ocr_single_line(self.device.image)
            count = parse_selected_count(text)
            if count is not None:
                logger.attr("PetsReleaseSelected", f"{text!r} -> {count}")
                return count
            if self.handle_touch_to_close(interval=1):
                continue
            if timeout.reached():
                logger.warning("Pets: could not read Selected Pet(s) count")
                return None

    def _confirm_release(self) -> bool:
        self.device.click_record_remove(self.RELEASE_CONFIRM_BUTTON)
        self.device.click(self.RELEASE_CONFIRM_BUTTON)
        timeout = Timer(8, count=32).start()
        while 1:
            self.device.screenshot()
            if self.appear(PETS_RELEASE_CONFIRM):
                self.device.click(PETS_RELEASE_CONFIRM)
                logger.info("Pets: confirmed release")
                break
            if self.handle_network_error():
                continue
            if timeout.reached():
                logger.warning("Pets: release confirmation dialog did not appear")
                return False

        timeout = Timer(20, count=80).start()
        while 1:
            self.device.screenshot()
            if self.handle_touch_to_close(interval=1):
                continue
            if self.handle_network_error():
                continue
            dialog_open = self.appear(PETS_RELEASE_CONFIRM) or self.appear(
                PETS_RELEASE_REWARD
            )
            if not dialog_open and self.match_template_color(PETS_RELEASE_CHECK):
                return True
            if timeout.reached():
                logger.warning("Pets: release reward popup did not finish")
                return False

    def _return_to_pet_house(self) -> bool:
        timeout = Timer(12, count=48).start()
        while 1:
            self.device.screenshot()
            if self.handle_touch_to_close(interval=1):
                continue
            if self.appear(page_pets.check_button):
                return True
            if self.appear_then_click(BACK, interval=1.0):
                continue
            if timeout.reached():
                logger.warning("Pets: could not return to Pet House")
                return False

    def _auto_release_low_grade(self) -> bool:
        logger.info("Pets: pack is full, trying Auto Select release")
        if not self._open_release_screen():
            return False
        if not self._open_auto_select_settings():
            self._return_to_pet_house()
            return False
        if not self._configure_auto_select():
            self._return_to_pet_house()
            return False
        selected = self._read_selected_count()
        if selected is None:
            self._return_to_pet_house()
            return False
        if selected <= 0:
            logger.info("Pets: Auto Select found no eligible level-1 pets")
            self._return_to_pet_house()
            return False
        logger.info(f"Pets: Auto Select picked {selected} pet(s) to release")
        if not self._confirm_release():
            self._return_to_pet_house()
            return False
        self._return_to_pet_house()
        self.device.screenshot()
        count = self._read_pack_count()
        if count is not None:
            logger.info(
                f"Pets: release finished, pack {count[0]}/{count[1]}"
            )
            return count[0] < count[1]
        logger.warning("Pets: pack count unreadable after release")
        return False

    def _enter_pets(self) -> bool:
        if not hasattr(self.device, "image") or self.device.image is None:
            self.device.screenshot()
        self.ui_goto(page_pets)
        return True

    def _enter_adoption(self) -> bool:
        logger.info("Enter adoption")
        timeout = Timer(10, count=20).start()
        while 1:
            self.device.screenshot()

            if timeout.reached():
                logger.warning("Enter adoption timeout")
                return False

            if self.appear(ADOPTION_CHECK):
                return True

            if self.appear_then_click(ADOPTION_ENTRY, interval=2):
                continue

            if self.ui_additional():
                continue
            if self.handle_network_error():
                continue

    def _adopt_one_free(self) -> bool:
        logger.info("Adopt one free")
        timeout = Timer(10, count=20).start()
        while 1:
            self.device.screenshot()

            if timeout.reached():
                logger.warning("Adoption click timeout")
                return False

            in_adoption = self.appear(ADOPTION_CHECK)
            if in_adoption and self.appear(ADOPTION_FREE_UNAVAILABLE):
                logger.info("Free adoption already used today, skip")
                self._no_free = True
                return False

            if in_adoption and not self._pack_full_checked:
                full = self._check_pack_full_by_ocr()
                if full is False:
                    self._pack_full_checked = True
                else:
                    self._pack_full_retry += 1
                    if self._pack_full_retry >= 2:
                        self._pack_full_checked = True

            if self.appear_then_click(ADOPTION_ONE_FREE, interval=1):
                return True

            if not in_adoption:
                if self.ui_additional():
                    continue
            if self.handle_network_error():
                continue

    def _wait_adoption_result(self) -> bool:
        logger.info("Wait adoption result")
        timeout = Timer(20, count=40).start()
        result_saved = False
        close_need = 0

        while 1:
            self.device.screenshot()

            if timeout.reached():
                logger.warning("Adoption result timeout")
                return False

            if self.appear(page_pets.check_button):
                return True

            if self.appear(ADOPTION_RESULT):
                if not result_saved:
                    self._save_result(tag="adoption")
                    result_saved = True
                    close_need = 2

            if self.appear(PETS_PACK_FULL):
                logger.critical(
                    "Pets pack full popup detected after adoption. "
                    "Please clear pet inventory before running Pets again."
                )
                raise RequestHumanTakeover

            # test if interval sets to 0
            if close_need > 0:
                if self.handle_ad_buff_x_close(interval=0):
                    close_need -= 1
                    timeout.reset()
                continue

            if self.handle_ad_buff_x_close(interval=0):
                timeout.reset()
                continue

            if self.ui_additional():
                timeout.reset()
                continue
            if self.handle_network_error():
                timeout.reset()
                continue

    def run(self):
        logger.hr("Pets", level=1)
        if not self.device.app_is_running():
            from tasks.login.login import Login
            Login(self.config, device=self.device).app_start()

        self._no_free = False
        self._pack_full_checked = False
        self._pack_full_retry = 0
        self._enter_pets()
        pack = self._precheck_pack_count_on_pets()
        if pack is None:
            logger.warning("Pets: pack count could not be read safely")
            self.config.task_delay(minute=30)
            return False
        self._pack_full_checked = True
        if pack[0] >= pack[1]:
            auto_release = bool(
                getattr(self.config, "Pets_AutoReleaseLowGrade", False)
            )
            if auto_release and server.lang != "global_en":
                logger.warning(
                    "Pets: AutoReleaseLowGrade currently supports the English "
                    f"client only; skip adoption for language={server.lang}"
                )
                self.config.task_delay(server_update=True)
                return True
            if not auto_release:
                logger.critical(
                    f"Pets pack full: {pack[0]}/{pack[1]}. "
                    "Auto release is disabled; clear the pack or enable it."
                )
                raise RequestHumanTakeover
            if not self._auto_release_low_grade():
                logger.warning(
                    "Pets: no room was freed by Auto Select release; "
                    "skip adoption this run"
                )
                self.ui_goto(page_pets)
                self.config.task_delay(server_update=True)
                return True
        if not self._enter_adoption():
            return False
        if not self._adopt_one_free():
            if self._no_free:
                self.ui_goto(page_pets)
                self.config.task_delay(server_update=True)
                return True
            return False
        if not self._wait_adoption_result():
            return False

        self.ui_goto(page_pets)
        self.config.task_delay(server_update=True)
        return True


def debug_step(config, device):
    task = Pets(config, device=device)
    task._enter_pets()
