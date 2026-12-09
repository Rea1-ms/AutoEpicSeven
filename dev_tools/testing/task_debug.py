"""Shared instance and device setup for running a single game step manually."""

import argparse
from importlib import import_module


def run_step(module_name, task_name, description):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("config", help="网页中已有的实例名称")
    name = parser.parse_args().config

    from module.config.utils import alas_instance

    if name not in alas_instance(include_default=False):
        parser.error("找不到该配置实例，请使用网页中的实例名称")

    from module.config.config import AzurLaneConfig
    from module.device.device import Device

    config = AzurLaneConfig(name, task=task_name)
    device = Device(config=config)
    device.screenshot()
    # Page registration depends on the server selected by Device.
    import_module(module_name).debug_step(config, device)
