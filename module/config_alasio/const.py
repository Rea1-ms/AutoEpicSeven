import sys
from pathlib import Path
from textwrap import dedent

from alasio.config.entry.mod_entry import ModEntry, ModEntryModel

if __name__ == '__main__' and not __package__:
    sys.path[0] = str(Path(__file__).resolve().parents[2])

from module.config import server
from module.config.config_manual import ManualConfig
from module.config.visibility import (
    DYNAMIC_HIDE_DEPENDENCIES,
    DYNAMIC_HIDE_TARGETS,
    iter_hidden_args,
)

entry = ModEntry.create(__file__, uppath=3)


class ConfigConst:
    EXCLUSIVE_MANUAL_TOOLS = True
    GUI_CONFIG_HIDDEN_TARGETS = DYNAMIC_HIDE_TARGETS
    GUI_CONFIG_HIDDEN_DEPENDENCIES = DYNAMIC_HIDE_DEPENDENCIES
    SCHEDULER_PRIORITY = ManualConfig.SCHEDULER_PRIORITY

    @staticmethod
    def gui_config_hidden(data):
        return set(iter_hidden_args(data))

    @staticmethod
    def gui_overview_sections(root, lang):
        from module.game_info.dashboard import sections
        return sections(root, lang)

    @staticmethod
    def gui_profile_overview_sections(root, config_name, lang):
        from module.game_info.dashboard import sections
        return sections(root, lang, config_name=config_name)

    @staticmethod
    def gui_set_overview_checked(root, config_name, check_id, checked):
        from module.game_info.dashboard import set_code_checked
        set_code_checked(root, config_name, check_id, checked)

    @staticmethod
    def gui_overview_progress(root, config_name, lang):
        from module.game_info.dashboard import progress
        return progress(root, config_name, lang)

    @staticmethod
    def gui_runtime_notifications(root):
        from module.runtime_events import RuntimeEvents
        return RuntimeEvents(Path(root) / 'log' / 'runtime-events.sqlite3')

    @staticmethod
    def gui_idle_preview(project_root, config_name, *, expected_device_key=None):
        from module.device.idle_preview import capture_idle_preview
        return capture_idle_preview(project_root, config_name, expected_device_key=expected_device_key)

    @staticmethod
    def gui_idle_preview_device(project_root, config_name):
        from module.device.idle_preview import preview_device_key
        return preview_device_key(project_root, config_name)


def generation_entry():
    """Declare the mod for generation, including before its first index exists."""
    data = ModEntryModel.build(
        name='aes',
        path_config='module/config_alasio',
        asset_lang=list(server.VALID_LANG),
        gui_language=['zh-CN', 'en-US', 'ja-JP', 'zh-TW'],
        gui_hide_tasks={
            'Alas.Game.PackageName': {
                name: ['RedeemCode']
                for name in ('auto', *server.VALID_SERVER) if not server.is_cn_server(name)
            },
        },
        scheduler_priority=dedent(ManualConfig.SCHEDULER_PRIORITY).strip(),
        exclude_tasks={
            'Alas.Game.PackageName': {
                name: ['RedeemCode'] for name in server.VALID_SERVER if server.is_oversea_server(name)
            },
        },
        # The game reads these earlier schemas on first use. Background
        # repair can run before a worker opens the profile for migration.
        repair_preserve_rows={
            # Community settings belong to the separate mod now. Keep old
            # profiles intact without scheduling their former tasks.
            'CommunityAio': ['CommunityAio', 'Scheduler'],
            'CommunityAuth': ['CommunityAuth', 'Scheduler'],
            'DataUpdate': ['Dashboard'],
            'LimitedActivity': ['LimitedActivity'],
            'SpecialActivity': ['SpecialActivity'],
        },
        provide_wheel=(),
    )
    return ModEntry(root=entry.root, data=data)


def generate():
    from alasio.ext import env

    from module.config_alasio.gen_i18n import AesIndexGenerator

    env.set_project_root(entry.root)
    AesIndexGenerator(generation_entry())._generate(gitadd=None)


if __name__ == '__main__':
    generate()
