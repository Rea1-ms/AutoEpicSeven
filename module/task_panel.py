"""Alasio's task detail panel provider. Only the declared game tools are exposed."""

import contextlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path


def community_panel(account, action, labels):
    from module.config_alasio.community_panel import state

    if action not in ('view', 'refresh'):
        raise ValueError('Unknown action')
    info = state(account)
    if not info:
        return {}
    controls = [{'kind': 'text', 'text': labels[info['status']]}]
    if info['expires_at'] is not None:
        deadline = datetime.fromtimestamp(info['expires_at'], tz=timezone.utc)
        controls.append({'kind': 'text', 'text': labels['expires'].format(deadline.isoformat())})
    controls.extend([
        {'kind': 'button', 'action': 'refresh', 'label': labels['refresh']},
        {'kind': 'link', 'url': info['url'], 'label': labels['community_link']},
    ])
    return {'title': labels['community'], 'description': labels['community_help'], 'controls': controls}


def dispatch(request):
    import yaml

    task = request['task']
    if task not in ('AutomatonTower', 'CommunityAuth'):
        return {}
    translations = yaml.safe_load(Path(__file__).with_name('task_panel.i18n.yaml').read_bytes())
    labels = translations.get(request['language'], translations['en-US'])
    account = request['config_name']
    action = request['action']
    try:
        if task == 'CommunityAuth':
            return community_panel(account, action, labels)

        from module.config_alasio.tower_panel import tower_panel
        from tasks.automaton_tower.policy import ProfileError
        from tasks.automaton_tower.profile_store import ProfileStore

        try:
            return tower_panel(ProfileStore(), account, action, request['payload'], labels)
        except ProfileError as exc:
            return {'error': str(exc)}
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return {'error': labels['invalid']}


def main():
    request = json.load(sys.stdin.buffer)
    # Third-party libraries may log to stdout. The parent consumes exactly
    # one JSON document; diagnostics are independent of the panel response.
    with contextlib.redirect_stdout(sys.stderr):
        project_root = os.environ.get('ALASIO_TASK_PANEL_PROJECT_ROOT')
        if project_root:
            from alasio.ext import env

            env.set_project_root(project_root)
        result = dispatch(request)
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode('utf-8'))


if __name__ == '__main__':
    main()
