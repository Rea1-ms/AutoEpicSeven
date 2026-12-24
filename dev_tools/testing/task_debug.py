"""Run a debug step or explicitly dispatch one configured game task."""

import argparse
from importlib import import_module


def _require_instance(parser, name):
    from module.config.utils import alas_instance

    if name not in alas_instance(include_default=False):
        parser.error("找不到该配置实例，请使用网页中的实例名称")


def load_config(parser, name, task_name):
    _require_instance(parser, name)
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


def _run_task(parser, name, task_name, wait):
    from module.execution_progress import DETAILED_TOOLS, run_tool_with_progress
    from module.logger import logger
    from module.webui.submodule.utils import get_tool_runner

    _require_instance(parser, name)
    logger.set_file_logger(name)
    # Manual tools construct their own device and select the server before
    # importing page assets. A purchase count of zero is a valid result.
    tool = get_tool_runner(task_name)
    if tool is not None:
        if task_name in DETAILED_TOOLS:
            return run_tool_with_progress(name, task_name, tool) is not False
        return tool(name) is not False

    import inflection

    from aes import AutoEpicSeven
    from module.config.config import AzurLaneConfig

    runner = AutoEpicSeven(name)
    runner.config = config = AzurLaneConfig(name, task=task_name)
    if task_name not in config.MANUAL_ONLY_TOOLS and not config.is_task_enabled(task_name):
        parser.error(f"实例 {name} 未启用 {task_name}，未执行任务")
    runner.wait_for_combat = wait
    return runner.run(inflection.underscore(task_name))


def run_step(module_name, task_name, description, *, configure_parser=None, screenshot=True, other_tasks=()):
    parser = argparse.ArgumentParser(description=f"默认单步调试：{description}", allow_abbrev=False)
    parser.add_argument("config", help="网页中已有的实例名称")
    mode = parser.add_mutually_exclusive_group() if configure_parser else parser
    mode.add_argument("--run", action="store_true",
                      help=f"按配置完整执行一次 {task_name}，可能消费资源并更新排期；不启动日常调度")
    if configure_parser is not None:
        configure_parser(mode)
    if other_tasks:
        parser.add_argument("--task", choices=(task_name, *other_tasks), help="指定 --run 执行的任务")
    if task_name == "Combat":
        parser.add_argument("--wait", action="store_true", help="与 --run 合用，等待本次托管战斗结算")
    args = parser.parse_args()
    wait = getattr(args, "wait", False)
    selected = getattr(args, "task", None)
    if args.run:
        if not _run_task(parser, args.config, selected or task_name, wait):
            raise SystemExit(1)
        return
    if wait or selected:
        parser.error("--wait 和 --task 只能与 --run 合用")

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
        help="目标页面名称（如 page_main）。Emulator.PackageName=auto 时先连接设备探测区服，再校验页面名",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--list",
        action="store_true",
        help="按指定区服离线列出页面，无需打开游戏或连接设备，不截图、不点击。自动探测模式不可用",
    )
    mode.add_argument(
        "--current",
        action="store_true",
        help="连接设备截图并打印当前页面名。已识别的常规页面只读，画面未识别或出现网络异常弹窗时，可能点击关闭弹窗或重试",
    )
    args = parser.parse_args(argv)
    if args.page and (args.list or args.current):
        parser.error("不能同时指定目标页面与 --list / --current")
    if not args.page and not args.list and not args.current:
        parser.error("请指定目标页面名称，或使用 --list / --current")

    _require_instance(parser, args.config)
    from module.config.deep import deep_get
    from module.config.server import VALID_SERVER
    from module.config.utils import filepath_config, read_file

    # The config updater replaces invalid select values with the default "auto".
    package = deep_get(read_file(filepath_config(args.config)), "Alas.Emulator.PackageName")
    if package == "auto":
        if args.list:
            parser.error("该实例未指定区服（Emulator.PackageName=auto），无法在不连接设备时列出区服页面")
    elif not isinstance(package, str) or package not in VALID_SERVER:
        _reject_invalid_package(parser, package)

    from module.config.config import AzurLaneConfig

    config = AzurLaneConfig(args.config, task="Alas")
    if config.Emulator_PackageName != package:
        parser.error(f"加载前后区服配置不一致（原始 Emulator.PackageName={package!r}），请检查实例配置")
    server_ready = init_server(config)
    if not server_ready and package != "auto":
        _reject_invalid_package(parser, package)

    if args.list:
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
    if not server_ready:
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
