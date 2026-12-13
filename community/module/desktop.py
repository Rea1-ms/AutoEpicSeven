"""Start the bundled community window. Only non-sensitive status crosses processes."""

import os
import subprocess
from hashlib import sha256
from pathlib import Path
from time import monotonic

from alasio.ext import env

STATES = {'opening', 'unconfirmed', 'ready', 'signed', 'expired', 'retry', 'local'}


def profile_id(config_name):
    return sha256(config_name.casefold().encode()).hexdigest()


def state_file(config_name):
    return Path(os.environ['APPDATA']) / 'aes' / 'community-browser' / profile_id(config_name) / 'state'


def state(config_name):
    if not os.environ.get('APPDATA'):
        return 'local'
    try:
        path = state_file(config_name)
        status = path.read_text(encoding='ascii').strip()
    except FileNotFoundError:
        return 'local'
    except (OSError, UnicodeError):
        return 'unconfirmed'
    return status if status in STATES else 'unconfirmed'


def use_local(config_name):
    # Explicit selection only. An expired desktop login must never trigger
    # a silent fallback to a different account in the legacy file.
    state_file(config_name).write_text('local', encoding='ascii')


def launcher():
    if os.name != 'nt' or not os.environ.get('APPDATA'):
        return None
    root = Path(env.PROJECT_ROOT)
    running = os.environ.get('AES_COMMUNITY_DESKTOP')
    if running:
        for directory in (root / 'aes-desktop', root / 'toolkit' / 'WebApp'):
            for filename in ('AES.exe', 'Alasio.exe'):
                exe = directory / filename
                if exe.is_file() and exe.resolve() == Path(running).resolve():
                    return [str(exe)]
    # Development uses the installer project's own Electron dependency.
    exe = root / 'deploy/Windows/installer/node_modules/electron/dist/electron.exe'
    entry = root / 'community/desktop/aes-entry.cjs'
    if exe.is_file() and entry.is_file():
        return [str(exe), str(entry)]
    return None


def launch(config_name, *, login):
    command = launcher()
    if not command:
        raise FileNotFoundError('Community desktop unavailable')
    action = 'login' if login else 'signin'
    command.append(f'--aes-community={action}:{profile_id(config_name)}')
    # The task panel exits immediately. Do not leave any pipe to the
    # short-lived panel open, or the backend would wait for the login.
    return subprocess.Popen(
        command, cwd=env.PROJECT_ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, env={k: v for k, v in os.environ.items()
                                      if not k.startswith(('E7_', 'ALASIO_', 'ELECTRON_', 'NODE_'))},
    )


def sign_in(config, check_stop, log):
    if config.CommunityAio.Actions or config.CommunityAio.Exchange:
        log('桌面登录仅执行每日签到。互动和积分兑换需要使用原有本机授权。')
    if not launcher():
        log('请从支持社区登录的桌面端启动，30 分钟后重试。')
        return False
    receipt = state_file(config.config_name)
    previous = receipt.stat().st_mtime_ns
    process = launch(config.config_name, login=False)
    deadline = monotonic() + 100
    try:
        while process.poll() is None and monotonic() < deadline:
            check_stop()
            try:
                process.wait(timeout=0.15)
            except subprocess.TimeoutExpired:
                continue
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=2)
    check_stop()
    current = state(config.config_name)
    if process.returncode == 0 and current == 'signed' and receipt.stat().st_mtime_ns != previous:
        log('官网已确认今日签到。')
        return True
    if process.returncode == 3:
        log('社区窗口正在使用，请先关闭登录窗口，30 分钟后重试。')
    elif current == 'expired':
        log('请在“社区登录”中重新登录，30 分钟后重试。')
    else:
        log('未能确认官网签到结果，30 分钟后重试。')
    return False
