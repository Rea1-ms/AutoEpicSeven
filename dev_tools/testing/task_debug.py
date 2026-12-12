"""Shared instance and device setup for running a single game step manually."""

import argparse
from importlib import import_module


def has_profile(name):
    """Check the existing native profile before loading a config can create an empty database."""
    from pathlib import Path

    from alasio.config.table.base import AlasioConfigDB
    from alasio.config.table.key import AlasioKeyTable
    from alasio.config.table.scan import validate_config_name
    from alasio.ext import env

    from module.config_alasio.const import entry

    if validate_config_name(name):
        return False
    env.set_project_root(entry.root)
    return (Path(AlasioConfigDB.config_file(name)).is_file()
            and AlasioKeyTable(name).mod_get() == entry.name)


def run_step(module_name, task_name, description):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("config", help="网页中已有的实例名称")
    name = parser.parse_args().config

    if not has_profile(name):
        parser.error("找不到该配置实例，请使用网页中的实例名称")

    from module.config.config import AzurLaneConfig
    from module.device.device import Device

    config = AzurLaneConfig(name, task=task_name)
    device = Device(config=config)
    device.screenshot()
    # Page registration depends on the server selected by Device.
    import_module(module_name).debug_step(config, device)
