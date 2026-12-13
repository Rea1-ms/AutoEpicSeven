"""CN community login and local authorization status for the current profile."""

import contextlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

COMMUNITY_URL = 'https://epic7-community.zlongame.com/'


def status(name):
    import aio

    path = Path(aio.get_default_credentials_path(name))
    if not path.is_file():
        return 'missing', None
    try:
        data = aio.load_credentials_file(str(path))
        expires = aio.get_token_expiry(data.get('token', ''))
        deadline = datetime.fromtimestamp(expires, tz=timezone.utc) if expires is not None else None
        if deadline is not None and deadline <= datetime.now(timezone.utc):
            return 'expired', deadline
        # Resolve with the same rules as the scheduler. No requests are sent.
        aio.resolve_credentials_inputs(credentials_file=str(path), use_environment=False)
        return 'valid', deadline
    except (ValueError, TypeError, OverflowError, OSError):
        return 'unavailable', None


def dispatch(request):
    from . import desktop
    from .profile import authorization_name, open_profile

    if request['task'] != 'CommunityAuth':
        return {}
    translations = yaml.safe_load(Path(__file__).with_name('task_panel.i18n.yaml').read_bytes())
    labels = translations.get(request['language'], translations['en-US'])
    action = request['action']
    if action not in ('view', 'refresh', 'login', 'use_local'):
        return {'error': labels['invalid']}
    try:
        config = open_profile(request['config_name'])
        name = config.config_name
        current = desktop.state(name)
        if action == 'login':
            if not desktop.launcher():
                return {'error': labels['no_desktop']}
            desktop.launch(name, login=True)
            current = 'opening'
        if action == 'use_local' and current != 'local':
            if status(authorization_name(config))[0] != 'valid':
                return {'error': labels['missing']}
            desktop.use_local(name)
            current = 'local'
        if current == 'local':
            state, deadline = status(authorization_name(config))
        else:
            state, deadline = 'desktop_' + current, None
    except (KeyError, ValueError, OSError):
        return {'error': labels['invalid']}
    controls = [{'kind': 'text', 'text': labels[state]}]
    if deadline is not None:
        controls.append({'kind': 'text', 'text': labels['expires'].format(deadline.isoformat())})
    controls.extend([
        {'kind': 'button', 'action': 'login', 'label': labels['login']},
        {'kind': 'button', 'action': 'refresh', 'label': labels['refresh']},
    ])
    if current != 'local':
        controls.append({'kind': 'button', 'action': 'use_local', 'label': labels['use_local']})
    controls.append({'kind': 'link', 'url': COMMUNITY_URL, 'label': labels['community_link']})
    return {'title': labels['community'], 'description': labels['community_help'], 'controls': controls}


if __name__ == '__main__':
    with contextlib.redirect_stdout(sys.stderr):
        from alasio.ext import env

        env.set_project_root(os.environ['ALASIO_TASK_PANEL_PROJECT_ROOT'])
        result = dispatch(json.load(sys.stdin.buffer))
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode('utf-8'))
