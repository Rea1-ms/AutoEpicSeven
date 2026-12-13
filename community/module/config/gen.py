"""Generate this mod's configuration from the community directory."""

from pathlib import Path

from alasio.config.entry.mod_entry import ModEntry, ModEntryModel
from alasio.config_dev.gen_index import IndexGenerator
from alasio.ext import env


def generate():
    root = Path(__file__).resolve().parents[2]
    env.set_project_root(str(root))
    data = ModEntryModel.build(
        name='E7Community',
        scheduler_priority='CommunityAio',
        gui_language=['zh-CN', 'en-US', 'ja-JP', 'zh-TW'],
        task_entry_folders=['module'],
        provide_wheel=(),
    )
    IndexGenerator(ModEntry(root=str(root), data=data))._generate(gitadd=None)


if __name__ == '__main__':
    generate()
