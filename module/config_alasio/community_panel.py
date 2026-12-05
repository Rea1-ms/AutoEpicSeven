"""Public, read-only status for the CN community credentials on this machine."""

import time

from community.aio import get_token_expiry, load_credentials_file
from module.config.server import is_cn_server
from module.config_alasio.task_config import TaskConfig
from tasks.community_auth.community_auth import CommunityAuth

COMMUNITY_URL = 'https://epic7-community.zlongame.com/'


def state(config_name: str) -> dict:
    """Return an empty panel for other servers. Expiry is in Unix seconds."""
    config = TaskConfig(config_name, task='Alas')
    package = config.Game.PackageName
    if not package or not is_cn_server(package):
        return {}

    path = CommunityAuth._credentials_path(config.for_task('CommunityAuth'))
    try:
        credentials = load_credentials_file(path)
    except ValueError as exc:
        # The loader wraps file and JSON errors. Their messages may include a
        # local profile path, so only the public status enum goes to the UI.
        status = 'missing' if isinstance(exc.__cause__, FileNotFoundError) else 'unavailable'
        return {'status': status, 'expires_at': None, 'url': COMMUNITY_URL}

    if not all(credentials.get(key) for key in ('token', 'pd_did', 'pd_dvid')):
        return {'status': 'unavailable', 'expires_at': None, 'url': COMMUNITY_URL}

    expires_at = get_token_expiry(credentials['token'])
    status = 'expired' if expires_at is not None and expires_at <= time.time() else 'valid'
    return {'status': status, 'expires_at': expires_at, 'url': COMMUNITY_URL}
