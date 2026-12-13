"""One user-authorized CN community run and its retry policy."""

from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from time import monotonic

from alasio.base.servertime import random_time
from alasio.ext import env
from filelock import FileLock, Timeout

CHINA = timezone(timedelta(hours=8))


class CheckInStopped(Exception):
    """The worker was stopped before the current run finished."""


def next_midnight(now):
    tomorrow = now.astimezone(CHINA).date() + timedelta(days=1)
    return datetime.combine(tomorrow, datetime.min.time(), tzinfo=CHINA).astimezone(timezone.utc)


def wait_for_stop(stop, seconds):
    # Alasio sends KeyboardInterrupt on an immediate stop. Windows delivers
    # it only when Event.wait returns. Yield well before the 1 s kill timeout.
    deadline = monotonic() + seconds
    while (remaining := deadline - monotonic()) > 0:
        if stop.wait(min(remaining, 0.2)):
            return True
    return stop.is_set()


def check_in(config, stop, log):
    from . import desktop
    from .profile import authorization_name

    def check_stop():
        if stop.is_set():
            raise CheckInStopped

    def delay(seconds):
        if wait_for_stop(stop, random_time(seconds)):
            raise CheckInStopped

    check_stop()
    try:
        browser = desktop.state(config.config_name) != 'local'
        name = config.config_name if browser else authorization_name(config)
        identity = sha256(name.casefold().encode()).hexdigest()
        directory = Path(env.PROJECT_ROOT) / '.cache' / 'community'
        directory.mkdir(parents=True, exist_ok=True)
        with FileLock(directory / f'{identity}.lock', timeout=0):
            if browser:
                return desktop.sign_in(config, check_stop, log)

            import aio

            client = aio.profile_client(name, sleep_func=delay, stop_checker=check_stop, log_func=lambda _: None)
            try:
                result = client.run(
                    browse_target=aio.DEFAULT_BROWSE_TARGET,
                    like_target=aio.DEFAULT_LIKE_TARGET,
                    share_target=aio.DEFAULT_SHARE_TARGET,
                    topic_pages=aio.DEFAULT_TOPIC_PAGES,
                    topic_page_size=aio.DEFAULT_TOPIC_PAGE_SIZE,
                    goods_pages=aio.DEFAULT_GOODS_PAGES,
                    goods_page_size=aio.DEFAULT_GOODS_PAGE_SIZE,
                    skip_actions=not config.CommunityAio.Actions,
                    skip_exchange=not config.CommunityAio.Exchange,
                )
            finally:
                client.session.close()
    except CheckInStopped:
        raise
    except Timeout:
        log('同一份社区授权正在使用中，30 分钟后重试。')
        return False
    except ValueError:
        log('请在“社区登录”中检查本机授权，30 分钟后重试。')
        return False
    except Exception as exc:  # noqa: BLE001 - reschedule without logging private request details
        # The API client may include private paths or server payloads in an
        # exception. Only the exception type is safe for the shared GUI log.
        log(f'社区请求失败（{type(exc).__name__}），30 分钟后重试。')
        return False

    if result.get('skipped_reason') == 'role_not_bound':
        log('社区账号未绑定国服角色，明天再检查。')
        return True
    if not result['sign_ok']:
        log('社区签到失败，30 分钟后重试。')
        return False
    log('今日社区签到已完成。')
    if actions := result.get('action_summary'):
        log(f"社区互动完成，浏览 {actions['browse']} 次，点赞 {actions['like']} 次，分享 {actions['share']} 次。")
    if exchange := result.get('exchange_summary'):
        log(f"社区积分兑换完成，共 {exchange['count']} 次。")
    return True
