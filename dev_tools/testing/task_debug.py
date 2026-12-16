"""Shared instance and device setup for running a single game step manually."""

import argparse
from importlib import import_module


def load_config(parser, name, task_name):
    from module.config.utils import alas_instance

    if name not in alas_instance(include_default=False):
        parser.error("找不到该配置实例，请使用网页中的实例名称")

    from module.config.config import AzurLaneConfig

    return AzurLaneConfig(name, task=task_name)


def init_server(config):
    import module.config.server as server_

    package = getattr(config, "Emulator_PackageName", None)
    if not isinstance(package, str) or not package.strip():
        return False
    try:
        normalized = server_.to_server(package)
    except ValueError:
        return False
    server_.server = normalized
    server_.set_lang(
        server_.map_assets_lang(
            normalized,
            getattr(config, "Emulator_GameLanguage", "cn"),
        )
    )
    return True


def _reject_invalid_package(parser, package):
    if not isinstance(package, str) or not package.strip():
        parser.error(f"该实例未配置有效区服（Emulator.PackageName={package!r} 为空），请先在网页配置中选定区服")
    parser.error(f"该实例区服配置无效（Emulator.PackageName={package!r}），请先在网页配置中选定有效区服")


def open_device(config, *, screenshot=True):
    from module.device.device import Device

    device = Device(config=config)
    if screenshot:
        device.screenshot()
    return device


def run_step(module_name, task_name, description, *, configure_parser=None, screenshot=True):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("config", help="网页中已有的实例名称")
    if configure_parser is not None:
        configure_parser(parser)
    args = parser.parse_args()

    config = load_config(parser, args.config, task_name)
    need_screenshot = screenshot(args) if callable(screenshot) else screenshot
    device = open_device(config, screenshot=need_screenshot)
    # Page registration depends on the server selected by Device.
    module = import_module(module_name)
    if configure_parser is None:
        module.debug_step(config, device)
    else:
        module.debug_step(config, device, args)


def run_ui(argv=None):
    parser = argparse.ArgumentParser(
        description=(
            "通用界面导航调试：按实例区服列出已注册页面（--list，不连接设备）、"
            "识别当前页（--current）或跳转到指定页面（自动处理途中常规弹窗，不启动日常调度）。"
        )
    )
    parser.add_argument("config", help="网页中已有的实例名称")
    parser.add_argument(
        "page",
        nargs="?",
        help="目标页面名称（如 page_main、page_arena、page_store）",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--list",
        action="store_true",
        help="按该实例区服列出所有已注册 Page 名称（不连接设备、不截图、不点击）",
    )
    mode.add_argument(
        "--current",
        action="store_true",
        help="连接设备截首帧并打印当前页面名（已识别页面只读无点击）",
    )
    args = parser.parse_args(argv)
    if args.page and (args.list or args.current):
        parser.error("不能同时指定目标页面与 --list / --current")
    if not args.page and not args.list and not args.current:
        parser.error("请指定目标页面名称，或使用 --list / --current")

    config = load_config(parser, args.config, "Alas")
    package = getattr(config, "Emulator_PackageName", None)
    if args.list:
        if not init_server(config):
            if package == "auto":
                parser.error("该实例未指定区服（Emulator.PackageName=auto），无法在不连接设备时列出区服页面")
            _reject_invalid_package(parser, package)
        from tasks.base.page import Page

        for page_name in Page.all_pages:
            print(page_name)
        return

    if args.current:
        device = open_device(config, screenshot=True)
        from tasks.base.ui import UI

        current = UI(config, device=device).ui_get_current_page(skip_first_screenshot=True)
        print(current.name)
        return

    device = None
    if not init_server(config):
        if package != "auto":
            _reject_invalid_package(parser, package)
        device = open_device(config, screenshot=False)
    from tasks.base.page import Page

    target = Page.all_pages.get(args.page)
    if target is None:
        parser.error(f"当前区服未注册页面 '{args.page}'，请先使用 --list 查看可用页面")
    if device is None:
        device = open_device(config, screenshot=True)
    else:
        device.screenshot()
    from tasks.base.ui import UI

    UI(config, device=device).ui_ensure(target)
