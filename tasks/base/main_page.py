from module.base.resource import check_language_if_needed
from module.config import server
from module.exception import ScriptError
from module.logger import logger
from tasks.base.account_level import AccountLevelMixin
from tasks.base.page import Page, page_main
from tasks.base.popup import PopupHandler


class MainPage(AccountLevelMixin, PopupHandler):
    def check_lang_from_map_plane(self) -> str | None:
        """
        AES no longer uses HSR map-plane OCR to infer assets language.

        The active assets language is already derived from
        `Emulator_PackageName` + `Emulator_GameLanguage` during device
        connection. Return that language to the session that requested it.
        """
        logger.info(f'check_lang_from_map_plane skipped, use configured lang={server.lang}')
        return server.lang

    def handle_lang_check(self, page: Page) -> bool:
        """Run a pending check only when the main page is already visible."""
        if page != page_main:
            return False

        return check_language_if_needed(server.lang, self.check_lang_from_map_plane)

    def acquire_lang_checked(self) -> bool:
        """Return whether ui_ensure needs to refresh its current page."""
        return check_language_if_needed(server.lang, self._goto_main_and_check_lang)

    def _goto_main_and_check_lang(self) -> str | None:
        logger.info('acquire_lang_checked')
        try:
            goto = self.ui_goto
        except AttributeError:
            logger.critical('Method ui_goto() not found, class MainPage must be inherited by class UI')
            raise ScriptError

        goto(page_main)
        return self.check_lang_from_map_plane()
