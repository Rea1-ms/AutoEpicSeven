"""Automaton Tower WebUI extension strings must be localized, not hard-coded."""

import json
import re
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
I18N = ROOT / "module" / "config" / "i18n"
CJK = re.compile(r"[\u4e00-\u9fff]")


def load(language):
    return json.loads((I18N / f"{language}.json").read_text(encoding="utf-8"))


class AutomatonTowerWebUiTranslationTests(unittest.TestCase):
    def test_every_key_used_by_panel_is_declared_and_present_in_all_locales(self):
        gui = yaml.safe_load(
            (ROOT / "module/config/argument/gui.yaml").read_text(encoding="utf-8")
        )
        declared = set(gui["AutomatonTower"])
        source = (ROOT / "module/webui/automaton_tower.py").read_text(encoding="utf-8")
        used = set(re.findall(r"Gui\.AutomatonTower\.(\w+)", source))
        self.assertEqual(used, declared)
        for language in ("zh-CN", "zh-TW", "en-US", "ja-JP", "es-ES", "ru-RU"):
            words = load(language)["Gui"]["AutomatonTower"]
            self.assertEqual(set(words), declared, language)
            self.assertTrue(all(words.values()), language)

    def test_russian_and_english_panels_are_really_translated(self):
        ru = load("ru-RU")["Gui"]["AutomatonTower"]
        en = load("en-US")["Gui"]["AutomatonTower"]
        self.assertFalse([(key, value) for key, value in ru.items() if CJK.search(value)])
        self.assertGreaterEqual(sum(bool(re.search(r"[А-Яа-яЁё]", value)) for value in ru.values()), 30)
        self.assertEqual(en["ProfileTitle"], "Device profiles")
        self.assertEqual(ru["ProfileTitle"], "Профили устройств")
        self.assertNotEqual(en["ProfileTitle"], "装置方案")
        # The download filename must remain unchanged for the built-in zh-CN UI.
        self.assertEqual(load("zh-CN")["Gui"]["AutomatonTower"]["ExportFilename"], "月塔装置方案.yaml")

    def test_translation_helper_returns_russian_and_counts(self):
        from module.webui import lang

        lang.reload()
        self.assertEqual(
            lang._t("Gui.AutomatonTower.ProfileTitle", "ru-RU"),
            "Профили устройств",
        )
        self.assertEqual(
            lang._t("Gui.AutomatonTower.DebugHelp", "ru-RU").format(count=16),
            "В каталоге 16 устройств. Если профиль включён, при неизвестном устройстве сохраняется снимок, а выполнение останавливается.",
        )
        previous = lang.LANG
        try:
            lang.LANG = "ru-RU"
            self.assertEqual(lang.t("Gui.AutomatonTower.ProfileDownload"), "Скачать профиль")
            lang.LANG = "en-US"
            self.assertEqual(lang.t("Gui.AutomatonTower.ProfileDownload"), "Download profile")
        finally:
            lang.LANG = previous

    def test_russian_panel_render_contains_no_chinese_literals(self):
        from contextlib import ExitStack, nullcontext
        from types import SimpleNamespace
        from unittest.mock import Mock, patch

        from module.webui import automaton_tower as panel, lang
        from tasks.automaton_tower.profile_store import ProfileStore
        from tests.automaton_tower.test_device_profiles import workspace

        store = ProfileStore(workspace())
        calls = []

        def fake(name):
            def _record(*args, **kwargs):
                calls.append((name, args, kwargs))
                return Mock()

            return _record

        functions = (
            "put_text",
            "put_html",
            "put_warning",
            "put_select",
            "put_checkbox",
            "put_scope",
            "clear",
            "put_input",
            "put_buttons",
            "put_textarea",
            "put_file",
            "pin_on_change",
            "run_js",
            "toast",
            "close_popup",
        )
        previous = lang.LANG
        try:
            lang.reload()
            lang.LANG = "ru-RU"
            with ExitStack() as stack:
                stack.enter_context(patch.object(panel, "ProfileStore", return_value=store))
                stack.enter_context(patch.object(panel, "pin", {}))
                stack.enter_context(
                    patch.object(panel, "use_scope", side_effect=lambda *a, **kw: nullcontext())
                )
                stack.enter_context(
                    patch.object(panel, "popup", side_effect=lambda *a, **kw: nullcontext())
                )
                for name in functions:
                    stack.enter_context(patch.object(panel, name, side_effect=fake(name)))
                panel.render_profile_controls(SimpleNamespace(alas_name="offline"))
            strings = [
                str(value)
                for _, args, kwargs in calls
                for value in (*args, *kwargs.values())
            ]
            self.assertFalse([text for text in strings if CJK.search(text)])
            self.assertTrue(any("Профили устройств" in text for text in strings))
        finally:
            lang.LANG = previous
            lang.reload()


if __name__ == "__main__":
    unittest.main()
