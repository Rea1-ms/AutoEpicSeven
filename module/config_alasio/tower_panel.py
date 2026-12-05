"""Task detail controls using the same tower profile store as the game worker."""

from dataclasses import replace

from tasks.automaton_tower.policy import MAX_PROFILE_BYTES, ProfileError
from tasks.automaton_tower.profile_store import (
    ProfileStore,
    StaminaSettings,
    account_component,
)


def tower_panel(store: ProfileStore, account: str, action: str, payload: dict, labels: dict):
    account_component(account)
    result = {}
    if action in ('activate', 'edit', 'export') and not isinstance(payload.get('value'), str):
        raise ProfileError(labels['choose'])
    if action == 'activate':
        store.activate(account, payload['value'] or None)
    elif action == 'import':
        key = store.import_profile(payload['content'])
        store.activate(account, key)
    elif action == 'export':
        if not payload['value']:
            raise ProfileError(labels['choose'])
        result['download'] = {
            'name': 'tower-profile.yaml', 'text': store.export(payload['value']).decode('utf-8-sig'),
        }
    elif action == 'edit':
        source = payload['value'] or 'builtin:thief_back'
        result['editor'] = {
            'title': labels['edit'], 'text': store.export(source).decode('utf-8-sig'),
            'save': 'import', 'label': labels['save'],
        }
    elif action == 'debug':
        store.set_debug_enabled(account, payload['value'])
    elif action in ('refill', 'reserve'):
        field = 'enabled' if action == 'refill' else 'reserve_leaves'
        settings = replace(store.stamina(account), **{field: payload['value']})
        store.set_stamina(account, settings)
    elif action != 'view':
        raise ValueError('Unknown action')

    options = [{'value': '', 'label': labels['legacy']}]
    controls = []
    for profile in store.list_profiles():
        title = profile.name
        if not profile.builtin:
            title += ' · ' + profile.id.split(':', 1)[1][:6]
        if profile.error:
            controls.append({'kind': 'text', 'text': profile.error})
        options.append({'value': profile.id, 'label': title})
    try:
        active = store.active_id(account) or ''
    except ProfileError as exc:
        controls.append({'kind': 'text', 'text': str(exc)})
        active = ''
    if active not in {entry['value'] for entry in options}:
        options.append({'value': active, 'label': labels['unavailable']})
    controls.extend([
        {'kind': 'select', 'key': 'profile', 'label': labels['select'], 'value': active, 'options': options},
        {'kind': 'button', 'field': 'profile', 'label': labels['activate'], 'action': 'activate'},
        {'kind': 'upload', 'label': labels['import'], 'action': 'import',
         'max_bytes': MAX_PROFILE_BYTES, 'accept': '.yaml,.yml'},
        {'kind': 'button', 'field': 'profile', 'label': labels['export'], 'action': 'export'},
        {'kind': 'button', 'field': 'profile', 'label': labels['edit'], 'action': 'edit'},
    ])
    try:
        stamina = store.stamina(account)
    except ProfileError as exc:
        controls.append({'kind': 'text', 'text': str(exc)})
        stamina = StaminaSettings()
    controls.append({
        'kind': 'toggle', 'key': 'refill', 'label': labels['refill'], 'value': stamina.enabled, 'action': 'refill',
    })
    if stamina.enabled:
        controls.append({
            'kind': 'number', 'key': 'reserve', 'label': labels['reserve'],
            'value': stamina.reserve_leaves, 'action': 'reserve',
        })
    try:
        debug = store.debug_enabled(account)
    except ProfileError as exc:
        controls.append({'kind': 'text', 'text': str(exc)})
        debug = False
    controls.append({'kind': 'toggle', 'key': 'debug', 'label': labels['debug'], 'value': debug, 'action': 'debug'})
    return {'title': labels['tower'], 'description': labels['help'], 'controls': controls, **result}
